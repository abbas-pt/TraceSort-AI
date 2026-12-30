"""Physical parameters for the first TraceSort conveyor simulation."""

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class SimulationConfig:
    belt_length: float = 1.8
    belt_width: float = 0.5
    belt_thickness: float = 0.1
    belt_speed: float = 0.25
    belt_static_friction: float = 0.5
    belt_kinetic_friction: float = 0.35
    time_step: float = 1.0 / 240.0
    gravity: float = -9.81
    item_mass: float = 0.2
    item_half_extents: tuple[float, float, float] = (0.05, 0.05, 0.04)
    item_start_x: float = -0.7
    bin_count: int = 4
    bin_width: float = 0.22
    bin_depth: float = 0.25
    bin_wall_height: float = 0.18

    def __post_init__(self) -> None:
        positive_values = {
            "belt_length": self.belt_length,
            "belt_width": self.belt_width,
            "belt_thickness": self.belt_thickness,
            "time_step": self.time_step,
            "item_mass": self.item_mass,
            "bin_width": self.bin_width,
            "bin_depth": self.bin_depth,
            "bin_wall_height": self.bin_wall_height,
        }
        for name, value in positive_values.items():
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be a finite positive number")
        if not math.isfinite(self.belt_speed) or not 0.1 <= self.belt_speed <= 0.5:
            raise ValueError("belt_speed must be between 0.1 and 0.5 m/s")
        if not 0 <= self.belt_static_friction or not 0 <= self.belt_kinetic_friction:
            raise ValueError("friction coefficients must be non-negative")
        if self.bin_count != 4:
            raise ValueError("the current workcell requires exactly four sorting bins")

