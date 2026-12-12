"""生成 TaskFlow 图标（纯标准库，无 Pillow 依赖）。

画法：圆角方块背景 + 白色对勾，4 倍超采样抗锯齿，输出多尺寸 32 位 DIB 格式 ICO
（不用 PNG-in-ICO，因为 System.Drawing 与部分打包工具对后者支持不佳）。
"""

from __future__ import annotations

import struct
from pathlib import Path

BG = (37, 99, 235)     # #2563EB
FG = (255, 255, 255)
SS = 4                 # 超采样倍数


def in_rounded_rect(x: float, y: float, size: float, radius: float) -> bool:
    """点是否落在圆角矩形内（坐标为像素中心）。"""
    left, top, right, bottom = 0.0, 0.0, size, size
    if not (left <= x <= right and top <= y <= bottom):
        return False
    cx = min(max(x, left + radius), right - radius)
    cy = min(max(y, top + radius), bottom - radius)
    dx, dy = x - cx, y - cy
    return dx * dx + dy * dy <= radius * radius


def dist_to_segment(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    vx, vy = bx - ax, by - ay
    wx, wy = px - ax, py - ay
    length2 = vx * vx + vy * vy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, (wx * vx + wy * vy) / length2))
    dx, dy = px - (ax + t * vx), py - (ay + t * vy)
    return (dx * dx + dy * dy) ** 0.5


def render(size: int) -> list[list[tuple[int, int, int, int]]]:
    """按尺寸渲染 RGBA 像素。"""
    big = size * SS
    radius = big * 0.22
    half_stroke = big * 0.055
    points = [(0.30, 0.52), (0.44, 0.68), (0.71, 0.35)]
    segs = [
        (points[0][0] * big, points[0][1] * big, points[1][0] * big, points[1][1] * big),
        (points[1][0] * big, points[1][1] * big, points[2][0] * big, points[2][1] * big),
    ]

    # 在超采样网格上逐像素判定覆盖率
    canvas = [[(0, 0, 0, 0)] * size for _ in range(size)]
    for sy in range(size):
        for sx in range(size):
            r_sum = g_sum = b_sum = a_sum = 0
            for oy in range(SS):
                for ox in range(SS):
                    x = sx * SS + ox + 0.5
                    y = sy * SS + oy + 0.5
                    if not in_rounded_rect(x, y, big, radius):
                        continue
                    on_check = any(
                        dist_to_segment(x, y, ax, ay, bx, by) <= half_stroke for ax, ay, bx, by in segs
                    )
                    r, g, b = FG if on_check else BG
                    r_sum += r
                    g_sum += g
                    b_sum += b
                    a_sum += 255
            samples = SS * SS
            if a_sum == 0:
                continue
            count = a_sum // 255
            canvas[sy][sx] = (
                r_sum // count,
                g_sum // count,
                b_sum // count,
                a_sum // samples,
            )
    return canvas


def dib_bytes(size: int, pixels: list[list[tuple[int, int, int, int]]]) -> bytes:
    """生成 32 位 BGRA 的 DIB 数据（比 PNG-in-ICO 兼容性更好）。"""
    header = struct.pack(
        "<IiiHHIIiiII",
        40,            # biSize
        size,          # biWidth
        size * 2,      # biHeight（XOR 图 + AND 掩码）
        1,             # biPlanes
        32,            # biBitCount
        0,             # biCompression = BI_RGB
        size * size * 4,
        0, 0, 0, 0,
    )
    body = bytearray()
    for row in reversed(pixels):          # DIB 行序自下而上
        for r, g, b, a in row:
            body.extend((b, g, r, a))
    mask_row_bytes = ((size + 31) // 32) * 4
    return header + bytes(body) + bytes(mask_row_bytes * size)


def build_ico(sizes: list[int]) -> bytes:
    images = [dib_bytes(size, render(size)) for size in sizes]
    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries = b""
    for size, data in zip(sizes, images):
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return header + entries + b"".join(images)


def main() -> None:
    out = Path(__file__).resolve().parent / "icon.ico"
    sizes = [16, 32, 48, 64, 128, 256]
    out.write_bytes(build_ico(sizes))
    print(f"已生成 {out} ({out.stat().st_size} 字节, 尺寸: {sizes})")


if __name__ == "__main__":
    main()
