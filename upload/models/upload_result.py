from dataclasses import dataclass, field
from enum import Enum


class UploadStatus(Enum):
    SUCCESS = "Success"
    WARNING = "Warning"
    FAILURE = "Failure"


@dataclass
class UploadResult:
    status: UploadStatus
    message: str = ""
    website_fields: dict = field(default_factory=dict)  # what to tell the website about this listing


@dataclass
class ImageUploadResult:
    status: UploadStatus
    pic_id: int       # original index, used to restore order after parallel upload
    url: str = ""
