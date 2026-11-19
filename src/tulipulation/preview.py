"""Camera pictures for the page, as JPEG.

DimOS publishes camera pictures raw (640 x 480 RGB is 0.9 MB a picture, 28 MB a second at 30 Hz per camera).
Desktop's zenoh gateway hands a topic to a page as it is, so a browser, and above all one on another machine,
gets a few pictures a second and spends its time copying bytes. This module republishes each camera's pictures as
`sensor_msgs.CompressedImage` (JPEG) at a capped rate on `<topic>_jpeg`; the page draws those. The raw streams stay
as they are for the recorder, the detector and everything else in DimOS.
"""

from __future__ import annotations

import time
from typing import Any

from reactivex.disposable import Disposable

from dimos.core.core import rpc
from dimos.core.module import Module, ModuleConfig
from dimos.core.stream import In, Out
from dimos.msgs.sensor_msgs.CompressedImage import CompressedImage
from dimos.msgs.sensor_msgs.Image import Image

TOPICS = ("color_image", "cam1_color_image", "cam2_color_image", "cam3_color_image")


class PicturePreviewConfig(ModuleConfig):
    max_hz: float = 20.0
    quality: int = 72


class PicturePreview(Module):
    config: PicturePreviewConfig

    color_image: In[Image]
    cam1_color_image: In[Image]
    cam2_color_image: In[Image]
    cam3_color_image: In[Image]
    color_image_jpeg: Out[CompressedImage]
    cam1_color_image_jpeg: Out[CompressedImage]
    cam2_color_image_jpeg: Out[CompressedImage]
    cam3_color_image_jpeg: Out[CompressedImage]

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._last: dict[str, float] = {}
        self._sent: dict[str, int] = {}

    @rpc
    def start(self) -> None:
        super().start()
        for topic in TOPICS:
            source: In[Image] = getattr(self, topic)
            if source.transport is not None:
                self.register_disposable(Disposable(source.subscribe(lambda image, topic=topic: self._on_image(topic, image))))

    def _on_image(self, topic: str, image: Image) -> None:
        now = time.monotonic()
        if now - self._last.get(topic, 0.0) < 1.0 / self.config.max_hz:
            return
        self._last[topic] = now
        out: Out[CompressedImage] = getattr(self, f"{topic}_jpeg")
        out.publish(CompressedImage.from_image(image, "jpeg", quality=self.config.quality))
        self._sent[topic] = self._sent.get(topic, 0) + 1

    @rpc
    def preview_status(self) -> dict[str, Any]:
        """How many pictures were republished per camera topic."""
        return {"max_hz": self.config.max_hz, "quality": self.config.quality, "sent": dict(self._sent)}

