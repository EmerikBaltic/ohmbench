"""Background QThread simulation worker wrapping the pure-Python `SimulationSession`."""

from __future__ import annotations

from collections import deque
import math
import threading
import time
from typing import Iterable, Sequence

from PySide6.QtCore import (
    QCoreApplication,
    QObject,
    QThread,
    QTimer,
    Qt,
    Signal,
    Slot,
)

from circuitsim.canvas.connectivity import (
    PlacedComponentSpec,
    PointPx,
    WireSpec,
)
from circuitsim.engine.simulation_session import (
    SimulationFrame,
    SimulationSession,
    SimulationSpeed,
    SimulationState,
)


class _SessionThreadWorker(QObject):
    """Worker object living inside the background `QThread`."""

    frame_emitted = Signal(object)  # Emits immutable SimulationFrame
    sample_block_emitted = Signal(object)  # Emits immutable SampleBlock chunks

    def __init__(self) -> None:
        super().__init__()
        self.session: SimulationSession = SimulationSession()
        self._outbox_lock = threading.Lock()
        self._outbox_blocks: deque[object] = deque(maxlen=64)
        self._outbox_in_flight: bool = False
        self._latest_tick_frame: object | None = None
        self._tick_frame_in_flight: bool = False
        self._tick_counter: int = 0
        self.session.attach_scope_sink(self._on_sample_block)
        self._tick_timer: QTimer | None = None
        self.tick_interval_ms: int = 16  # ~60 FPS UI update rate
        self._last_tick_mono: float | None = None
        self._smoothed_wall_dt: float = 0.016
        self._step_remainder: float = 0.0
        self._cmd_lock = threading.Lock()
        self._latest_load_seq: int = 0
        self._halt_seq: int = 0

    def request_halt(self) -> int:
        """Increment halt sequence and cancel any in-flight solver step immediately."""
        with self._cmd_lock:
            self._halt_seq += 1
            self.session.request_cancel()
            return self._halt_seq

    def request_load_command(self) -> tuple[int, int]:
        """Cancel any active tick and record a new topology load sequence."""
        with self._cmd_lock:
            self._latest_load_seq += 1
            self.session.request_cancel()
            return (self._latest_load_seq, self._halt_seq)

    def request_cancel_and_token(self) -> int:
        """Cancel any active tick and return the current halt sequence token."""
        with self._cmd_lock:
            self.session.request_cancel()
            return self._halt_seq

    def _can_resume_active_solve(self, halt_seq: int) -> bool:
        """Clear cancel flag unless a Stop/Pause/Shutdown arrived after this command."""
        with self._cmd_lock:
            if self._halt_seq > halt_seq:
                return False
            self.session.clear_cancel()
            return True

    def _is_stale_load(self, load_seq: int) -> bool:
        with self._cmd_lock:
            return load_seq > 0 and load_seq < self._latest_load_seq

    def _on_sample_block(self, block: object) -> None:
        emit_wakeup = False
        with self._outbox_lock:
            self._outbox_blocks.append(block)
            if not self._outbox_in_flight:
                self._outbox_in_flight = True
                emit_wakeup = True
        if emit_wakeup:
            self.sample_block_emitted.emit(None)

    def drain_outbox_blocks(self) -> list[object]:
        with self._outbox_lock:
            blocks = list(self._outbox_blocks)
            self._outbox_blocks.clear()
            self._outbox_in_flight = False
            return blocks

    def drain_latest_tick_frame(self) -> object | None:
        with self._outbox_lock:
            frame = self._latest_tick_frame
            self._latest_tick_frame = None
            self._tick_frame_in_flight = False
            return frame

    def _reset_tick_outbox(self) -> None:
        self._tick_counter = 0
        self._last_tick_mono = None
        self._smoothed_wall_dt = float(self.tick_interval_ms) / 1000.0
        self._step_remainder = 0.0
        with self._outbox_lock:
            self._outbox_blocks.clear()
            self._outbox_in_flight = False
            self._latest_tick_frame = None
            self._tick_frame_in_flight = False

    def _ensure_timer(self) -> QTimer:
        if self._tick_timer is None:
            self._tick_timer = QTimer(self)
            self._tick_timer.setTimerType(Qt.TimerType.PreciseTimer)
            self._tick_timer.setInterval(self.tick_interval_ms)
            self._tick_timer.timeout.connect(self._on_tick)
        return self._tick_timer

    @Slot(object, object, object, int)
    @Slot(object, object, object, int, int, int)
    def handle_load_schematic(
        self,
        placed_specs: object,
        wire_specs: object,
        junctions: object,
        min_gen: int = 0,
        load_seq: int = 0,
        halt_seq: int = 0,
    ) -> None:
        if self._is_stale_load(load_seq):
            return
        timer = self._ensure_timer()
        self._reset_tick_outbox()
        can_run = self._can_resume_active_solve(halt_seq)
        frame = self.session.load_schematic(
            placed_specs,  # type: ignore[arg-type]
            wire_specs,  # type: ignore[arg-type]
            junctions,  # type: ignore[arg-type]
        )
        if not can_run and self.session.state == SimulationState.RUNNING:
            frame = self.session.stop()
        self.session._generation = max(self.session._generation, int(min_gen))
        if frame.generation < self.session._generation:
            frame = self.session.build_frame(node_voltages=frame.node_voltages)
        if frame.state == SimulationState.RUNNING and can_run:
            timer.start()
        else:
            timer.stop()
        self.frame_emitted.emit(frame)

    @Slot(object, int)
    @Slot(object, int, int, int)
    def handle_load_connectivity(
        self,
        connectivity: object,
        min_gen: int = 0,
        load_seq: int = 0,
        halt_seq: int = 0,
    ) -> None:
        if self._is_stale_load(load_seq):
            return
        timer = self._ensure_timer()
        self._reset_tick_outbox()
        can_run = self._can_resume_active_solve(halt_seq)
        frame = self.session.load_connectivity(connectivity)  # type: ignore[arg-type]
        if not can_run and self.session.state == SimulationState.RUNNING:
            frame = self.session.stop()
        self.session._generation = max(self.session._generation, int(min_gen))
        if frame.generation < self.session._generation:
            frame = self.session.build_frame(node_voltages=frame.node_voltages)
        if frame.state == SimulationState.RUNNING and can_run:
            timer.start()
        else:
            timer.stop()
        self.frame_emitted.emit(frame)

    @Slot()
    @Slot(int)
    @Slot(int, int)
    def handle_start(self, min_gen: int = 0, halt_seq: int = 0) -> None:
        if not self._can_resume_active_solve(halt_seq):
            return
        timer = self._ensure_timer()
        self._reset_tick_outbox()
        self.session._generation = max(self.session._generation, int(min_gen))
        frame = self.session.start()
        if frame.state == SimulationState.RUNNING:
            timer.start()
        else:
            timer.stop()
        self.frame_emitted.emit(frame)

    @Slot()
    def handle_pause(self) -> None:
        timer = self._ensure_timer()
        timer.stop()
        self._reset_tick_outbox()
        frame = self.session.pause()
        self.frame_emitted.emit(frame)

    @Slot()
    def handle_stop(self) -> None:
        timer = self._ensure_timer()
        timer.stop()
        self._reset_tick_outbox()
        frame = self.session.stop()
        self.frame_emitted.emit(frame)

    @Slot()
    @Slot(object)
    def handle_stop_sync(self, ack_event: object = None) -> None:
        """Stop timer, clear outbox, stop session, and signal completion event."""
        try:
            timer = self._ensure_timer()
            timer.stop()
            self._reset_tick_outbox()
            self.session.stop()
        finally:
            if isinstance(ack_event, threading.Event):
                ack_event.set()

    @Slot(str)
    def handle_set_speed(self, speed_value: str) -> None:
        self.session.speed = SimulationSpeed(speed_value)

    @Slot(str)
    @Slot(str, int)
    @Slot(str, int, int)
    def handle_set_engine_mode(
        self, engine_mode: str, min_gen: int = 0, halt_seq: int = 0
    ) -> None:
        can_run = self._can_resume_active_solve(halt_seq)
        self.session._generation = max(self.session._generation, int(min_gen))
        self.session.set_engine_mode(engine_mode)
        if self.session.state == SimulationState.RUNNING and can_run:
            self._reset_tick_outbox()
            frame = self.session.start()
            self.frame_emitted.emit(frame)
        elif self.session.state in (SimulationState.PAUSED, SimulationState.STOPPED, SimulationState.ERROR):
            self.frame_emitted.emit(self.session.build_frame())

    @Slot(object, int)
    def handle_set_timebase(self, seconds_per_div: object, points_per_div: int = 100) -> None:
        prev_dt = float(self.session.dt)
        sec_div = float(seconds_per_div) if seconds_per_div is not None else None
        if sec_div is None:
            self.session.detach_scope_sink(self._on_sample_block)
        else:
            self.session.attach_scope_sink(self._on_sample_block)
        new_dt = self.session.set_timebase(sec_div, points_per_div=int(points_per_div))
        if abs(new_dt - prev_dt) > 0.01 * max(prev_dt, 1e-12):
            with self._outbox_lock:
                self._outbox_blocks.clear()
                self._outbox_in_flight = False

    @Slot(str, int)
    @Slot(str, int, int)
    def handle_toggle_switch(
        self, switch_name: str, min_gen: int = 0, halt_seq: int = 0
    ) -> None:
        try:
            self._can_resume_active_solve(halt_seq)
            frame = self.session.toggle_switch(switch_name)
            self.session._generation = max(self.session._generation, int(min_gen))
            if frame.generation < self.session._generation:
                frame = self.session.build_frame(node_voltages=frame.node_voltages)
            self.frame_emitted.emit(frame)
        except Exception:
            pass

    @Slot(str, int)
    @Slot(str, int, int)
    def handle_reset_fuse(
        self, fuse_name: str, min_gen: int = 0, halt_seq: int = 0
    ) -> None:
        try:
            self._can_resume_active_solve(halt_seq)
            frame = self.session.reset_fuse(fuse_name)
            self.session._generation = max(self.session._generation, int(min_gen))
            if frame.generation < self.session._generation:
                frame = self.session.build_frame(node_voltages=frame.node_voltages)
            self.frame_emitted.emit(frame)
        except Exception:
            pass

    @Slot(str, str, object, int)
    @Slot(str, str, object, int, int)
    def handle_update_parameter(
        self,
        comp_name: str,
        param_key: str,
        raw_value: object,
        min_gen: int = 0,
        halt_seq: int = 0,
    ) -> None:
        try:
            self._can_resume_active_solve(halt_seq)
            frame = self.session.update_component_parameter(
                comp_name, param_key, raw_value  # type: ignore[arg-type]
            )
            self.session._generation = max(self.session._generation, int(min_gen))
            if frame.generation < self.session._generation:
                frame = self.session.build_frame(node_voltages=frame.node_voltages)
            self.frame_emitted.emit(frame)
        except Exception:
            pass

    @Slot()
    def _on_tick(self) -> None:
        if self.session.is_cancelled() or self.session.state != SimulationState.RUNNING:
            if self.session.state != SimulationState.RUNNING and self._tick_timer is not None:
                self._tick_timer.stop()
            return

        now_mono = time.perf_counter()
        nominal_dt = float(self.tick_interval_ms) / 1000.0
        if self._last_tick_mono is None:
            raw_wall = nominal_dt
        else:
            raw_wall = max(0.004, min(0.032, now_mono - self._last_tick_mono))
        self._last_tick_mono = now_mono
        # Blend measured frame period gently toward nominal 16 ms so pacing stays rock-steady
        self._smoothed_wall_dt = 0.75 * self._smoothed_wall_dt + 0.25 * raw_wall
        wall_dt = max(0.008, min(0.024, self._smoothed_wall_dt))

        target_sim_advance = wall_dt * self.session.speed.multiplier
        dt = max(1e-9, self.session.dt)
        exact_steps = (target_sim_advance / dt) + self._step_remainder
        steps = max(1, min(3000, int(math.floor(exact_steps + 1e-12))))
        self._step_remainder = max(0.0, min(1.0, exact_steps - float(steps)))

        frame = self.session.step_chunk(steps=steps, dt=dt, max_wall_budget_s=0.006)
        if frame.state != SimulationState.RUNNING:
            if self._tick_timer is not None:
                self._tick_timer.stop()
            self.frame_emitted.emit(frame)
            return

        self._tick_counter += 1
        if self._tick_counter == 1 or self._tick_counter % 3 == 0:
            emit_wakeup = False
            with self._outbox_lock:
                self._latest_tick_frame = frame
                if not self._tick_frame_in_flight:
                    self._tick_frame_in_flight = True
                    emit_wakeup = True
            if emit_wakeup:
                self.frame_emitted.emit(None)

    @Slot()
    @Slot(object)
    def cleanup_for_shutdown(self, ack_event: object = None) -> None:
        """Stop timer inside worker's thread, return worker affinity, and signal ack."""
        try:
            if self._tick_timer is not None:
                self._tick_timer.stop()
                self._tick_timer.deleteLater()
                self._tick_timer = None
            self.session.stop()
            app = QCoreApplication.instance()
            if app is not None and QThread.currentThread() is not app.thread():
                self.moveToThread(app.thread())
        finally:
            if isinstance(ack_event, threading.Event):
                ack_event.set()


class SimulationWorkerController(QObject):
    """Main-thread facade managing the background `QThread` simulation worker.

    All communication with `_SessionThreadWorker` occurs via queued Qt signals
    carrying immutable/picklable dataclasses so the GUI event loop never blocks.
    """

    frame_ready = Signal(object)  # Emits SimulationFrame on the main thread
    sample_block_ready = Signal(object)  # Emits SampleBlock chunks on the main thread

    # Internal queued signals to the worker thread
    _sig_load = Signal(object, object, object, int, int, int)
    _sig_load_connectivity = Signal(object, int, int, int)
    _sig_start = Signal(int, int)
    _sig_pause = Signal()
    _sig_stop = Signal()
    _sig_stop_sync = Signal(object)
    _sig_speed = Signal(str)
    _sig_set_engine = Signal(str, int, int)
    _sig_set_timebase = Signal(object, int)
    _sig_toggle_switch = Signal(str, int, int)
    _sig_reset_fuse = Signal(str, int, int)
    _sig_update_param = Signal(str, str, object, int, int)
    _sig_cleanup = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._thread = QThread(self)
        self._worker = _SessionThreadWorker()
        self._worker_moved_to_thread: bool = False
        self._is_shut_down: bool = False
        self._min_generation: int = 0

        self._sig_load.connect(
            self._worker.handle_load_schematic, Qt.ConnectionType.QueuedConnection
        )
        self._sig_load_connectivity.connect(
            self._worker.handle_load_connectivity, Qt.ConnectionType.QueuedConnection
        )
        self._sig_start.connect(
            self._worker.handle_start, Qt.ConnectionType.QueuedConnection
        )
        self._sig_pause.connect(
            self._worker.handle_pause, Qt.ConnectionType.QueuedConnection
        )
        self._sig_stop.connect(
            self._worker.handle_stop, Qt.ConnectionType.QueuedConnection
        )
        self._sig_stop_sync.connect(
            self._worker.handle_stop_sync,
            Qt.ConnectionType.QueuedConnection,
        )
        self._sig_speed.connect(
            self._worker.handle_set_speed, Qt.ConnectionType.QueuedConnection
        )
        self._sig_set_engine.connect(
            self._worker.handle_set_engine_mode, Qt.ConnectionType.QueuedConnection
        )
        self._sig_set_timebase.connect(
            self._worker.handle_set_timebase, Qt.ConnectionType.QueuedConnection
        )
        self._sig_toggle_switch.connect(
            self._worker.handle_toggle_switch, Qt.ConnectionType.QueuedConnection
        )
        self._sig_reset_fuse.connect(
            self._worker.handle_reset_fuse, Qt.ConnectionType.QueuedConnection
        )
        self._sig_update_param.connect(
            self._worker.handle_update_parameter, Qt.ConnectionType.QueuedConnection
        )
        self._sig_cleanup.connect(
            self._worker.cleanup_for_shutdown,
            Qt.ConnectionType.QueuedConnection,
        )
        self._worker.frame_emitted.connect(
            self._on_worker_frame, Qt.ConnectionType.QueuedConnection
        )
        self._worker.sample_block_emitted.connect(
            self._on_worker_sample_block, Qt.ConnectionType.QueuedConnection
        )
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.shutdown)

    def _ensure_thread_running(self) -> None:
        if self._is_shut_down:
            return
        if not self._worker_moved_to_thread:
            self._worker.moveToThread(self._thread)
            self._worker_moved_to_thread = True
        if not self._thread.isRunning():
            self._thread.start()

    @Slot(object)
    def _on_worker_frame(self, frame: object) -> None:
        """Drop stale pre-edit/pre-reset frames using the monotonic generation counter."""
        if self._is_shut_down:
            return
        if frame is None:
            frame = self._worker.drain_latest_tick_frame()
            if frame is None:
                return
        if getattr(frame, "generation", 0) < self._min_generation:
            return
        self.frame_ready.emit(frame)

    @Slot(object)
    def _on_worker_sample_block(self, block: object) -> None:
        """Forward coalesced high-rate oscilloscope SampleBlock chunks to main-thread listeners."""
        if self._is_shut_down:
            return
        if block is not None:
            self.sample_block_ready.emit(block)
            return
        for blk in self._worker.drain_outbox_blocks():
            if self._is_shut_down:
                break
            self.sample_block_ready.emit(blk)

    def load_schematic(
        self,
        placed_components: Sequence[PlacedComponentSpec],
        wires: Sequence[WireSpec],
        explicit_junctions: Iterable[PointPx] = (),
    ) -> None:
        """Send an updated schematic snapshot to the worker thread."""
        self._ensure_thread_running()
        self._min_generation += 1
        load_seq, halt_seq = self._worker.request_load_command()
        self._sig_load.emit(
            tuple(placed_components),
            tuple(wires),
            tuple(explicit_junctions),
            self._min_generation,
            load_seq,
            halt_seq,
        )

    def load_connectivity(self, connectivity: object) -> None:
        """Send a pre-extracted `ConnectivityResult` (built from `WireGraph`) to the worker."""
        self._ensure_thread_running()
        self._min_generation += 1
        load_seq, halt_seq = self._worker.request_load_command()
        self._sig_load_connectivity.emit(
            connectivity, self._min_generation, load_seq, halt_seq
        )

    def start(self) -> None:
        """Start or resume simulation on the worker thread."""
        self._ensure_thread_running()
        halt_seq = self._worker.request_cancel_and_token()
        self._sig_start.emit(self._min_generation, halt_seq)

    def pause(self) -> None:
        """Pause simulation on the worker thread."""
        if self._worker is not None:
            self._worker.request_halt()
        if self._thread.isRunning():
            self._sig_pause.emit()

    def stop(self, *, wait: bool = False) -> None:
        """Stop simulation and reset states on the worker thread without deadlocking the GUI."""
        self._min_generation += 1
        if self._worker is not None:
            self._worker.request_halt()
            self._worker.drain_latest_tick_frame()
            self._worker.drain_outbox_blocks()
        if self._thread.isRunning():
            if wait and self._worker_moved_to_thread and QThread.currentThread() is not self._thread:
                ack = threading.Event()
                self._sig_stop_sync.emit(ack)
                ack.wait(timeout=0.25)
            else:
                self._sig_stop.emit()
        elif self._worker is not None:
            self._worker.session.stop()

    def set_speed(self, speed: SimulationSpeed) -> None:
        """Change target simulation speed on the worker thread."""
        self._ensure_thread_running()
        self._sig_speed.emit(speed.value)

    def set_engine_mode(self, mode: str) -> None:
        """Update solver engine mode (`auto`, `ohmbench_live`, `ngspice`)."""
        if not self._worker_moved_to_thread and not self._thread.isRunning():
            self._worker.session.set_engine_mode(mode)
            return
        self._ensure_thread_running()
        self._min_generation += 1
        halt_seq = self._worker.request_cancel_and_token()
        self._sig_set_engine.emit(str(mode), self._min_generation, halt_seq)

    def clear_outbox_blocks(self) -> None:
        """Discard queued stale SampleBlock chunks without resetting simulation state."""
        if self._worker is not None:
            self._worker.drain_outbox_blocks()

    def set_timebase(
        self, seconds_per_div: float | None, points_per_div: int = 100
    ) -> None:
        """Couple worker solver dt to an active DSO timebase without resetting state."""
        self._ensure_thread_running()
        self._sig_set_timebase.emit(seconds_per_div, int(points_per_div))

    def toggle_switch(self, switch_name: str) -> None:
        """Toggle a switch live on the worker thread."""
        self._ensure_thread_running()
        self._min_generation += 1
        halt_seq = self._worker.request_cancel_and_token()
        self._sig_toggle_switch.emit(switch_name, self._min_generation, halt_seq)

    def reset_fuse(self, fuse_name: str) -> None:
        """Reset a blown fuse live on the worker thread and ignore stale pre-reset frames."""
        self._ensure_thread_running()
        self._min_generation += 1
        halt_seq = self._worker.request_cancel_and_token()
        self._sig_reset_fuse.emit(fuse_name, self._min_generation, halt_seq)

    def update_component_parameter(
        self, comp_name: str, param_key: str, value: object
    ) -> None:
        """Update a component parameter live on the worker thread."""
        self._ensure_thread_running()
        self._min_generation += 1
        halt_seq = self._worker.request_cancel_and_token()
        self._sig_update_param.emit(
            comp_name, param_key, value, self._min_generation, halt_seq
        )

    def shutdown(self) -> None:
        """Cleanly stop the worker timer and join the background `QThread`."""
        if self._is_shut_down:
            return
        self._is_shut_down = True

        if self._worker is not None:
            self._worker.request_halt()

        app = QCoreApplication.instance()
        if app is not None:
            try:
                app.aboutToQuit.disconnect(self.shutdown)
            except (RuntimeError, TypeError):
                pass

        if self._worker is not None:
            try:
                self._worker.frame_emitted.disconnect(self._on_worker_frame)
            except (RuntimeError, TypeError):
                pass
            try:
                self._worker.sample_block_emitted.disconnect(self._on_worker_sample_block)
            except (RuntimeError, TypeError):
                pass

        if self._thread.isRunning():
            if self._worker_moved_to_thread and QThread.currentThread() is not self._thread:
                try:
                    ack = threading.Event()
                    self._sig_cleanup.emit(ack)
                    ack.wait(timeout=0.5)
                except RuntimeError:
                    pass
            self._thread.quit()
            self._thread.wait(1000)
        elif self._worker is not None and not self._worker_moved_to_thread:
            self._worker.cleanup_for_shutdown()

        if self._worker is not None:
            try:
                self._worker.deleteLater()
            except RuntimeError:
                pass
