"""Shared helpers for the Zhiye test-suite."""
from __future__ import annotations

SAMPLE_TEXT = (
    "细胞呼吸\n\n"
    "细胞呼吸是细胞将有机物氧化分解，释放能量并生成 ATP 的过程。\n\n"
    "一、有氧呼吸\n\n"
    "有氧呼吸需要氧气参与，主要在线粒体中进行，分为三个阶段：糖酵解、三羧酸循环和电子传递链。\n\n"
    "二、无氧呼吸\n\n"
    "无氧呼吸在细胞质基质中进行，不需要氧气参与。乳酸发酵的产物是乳酸，酒精发酵的产物是酒精和二氧化碳。\n\n"
    "练习：\n"
    "1. 有氧呼吸的主要场所是____。\n"
)


def upload_text(client, text: str = SAMPLE_TEXT, filename: str = "细胞呼吸.txt"):
    """Upload plain text through the public API and return the document object."""
    response = client.post(
        "/api/documents",
        files={"file": (filename, text.encode("utf-8"), "text/plain")},
    )
    assert response.status_code == 200, response.text
    return response.json()["document"]
