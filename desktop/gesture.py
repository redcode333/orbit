"""What Ctrl + Shift means, worked out from what is held down. No window code, so it is testable.

A tap of the two keys alone starts or stops talking. Holding them and moving the mouse draws;
letting go hands over the line. Any other key or mouse button cancels, so shortcuts keep working.
"""

from dataclasses import dataclass, field

TAP_SECONDS = 0.4
# The mouse may wobble this far during a tap.
STILL = 12
# A line smaller than this either way is not a circle round anything.
SMALLEST = 40

Point = tuple[int, int]


@dataclass(frozen=True)
class Tap:
    pass


@dataclass(frozen=True)
class Circle:
    points: tuple[Point, ...]


@dataclass
class Gesture:
    # idle: waiting. armed: both keys down. drawing: the mouse has moved.
    # spent: nothing more can happen until both keys are up.
    state: str = "idle"
    since: float = 0.0
    released: float | None = None
    points: list[Point] = field(default_factory=list[Point])

    def step(
        self, ctrl: bool, shift: bool, other: bool, mouse: Point, now: float
    ) -> Tap | Circle | None:
        if self.state == "idle":
            if other and (ctrl or shift):
                self.state = "spent"
            elif ctrl and shift:
                self.state, self.since, self.released = "armed", now, None
                self.points = [mouse]
            return None
        if self.state == "spent":
            if not ctrl and not shift:
                self.state = "idle"
            return None
        if other:
            self.state = "spent" if ctrl or shift else "idle"
            return None
        if self.state == "armed":
            return self._armed(ctrl, shift, mouse, now)
        return self._drawing(ctrl, shift, mouse)

    def _armed(self, ctrl: bool, shift: bool, mouse: Point, now: float) -> Tap | None:
        start = self.points[0]
        moved = abs(mouse[0] - start[0]) > STILL or abs(mouse[1] - start[1]) > STILL
        if ctrl and shift:
            if self.released is not None:
                self.state = "spent"  # let go of one and pressed it again
            elif moved:
                self.state = "drawing"
                self.points.append(mouse)
            return None
        if self.released is None:
            self.released = now
        if ctrl or shift:
            return None
        self.state = "idle"
        return Tap() if not moved and self.released - self.since <= TAP_SECONDS else None

    def _drawing(self, ctrl: bool, shift: bool, mouse: Point) -> Circle | None:
        if ctrl and shift:
            if mouse != self.points[-1] and len(self.points) < 4000:
                self.points.append(mouse)
            return None
        self.state = "spent" if ctrl or shift else "idle"
        across = [x for x, _ in self.points]
        down = [y for _, y in self.points]
        big = max(across) - min(across) >= SMALLEST and max(down) - min(down) >= SMALLEST
        return Circle(tuple(self.points)) if big else None
