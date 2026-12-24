# backend/classes.py
from enum import IntEnum
from pydantic import BaseModel, Field

class StreamClass(IntEnum):
CARDBOARD = 0
PLASTIC_BOTTLE = 1
CAN = 2
TETRAPAK = 3
REJECT = 4

class DetectionPayload(BaseModel):
item_id: str
stream_id: StreamClass
confidence: float = Field(ge=0.0, le=1.0)
x: float
y: float
z: float
yaw_rad: float
