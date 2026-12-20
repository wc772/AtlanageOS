"""将 32 单位轮廓栅格化成桌面和 Dock 使用的单色字形。"""
from math import cos, sin, tau


def loop(x, y, r):
    return [(x + r*cos(i*tau/40), y + r*sin(i*tau/40)) for i in range(41)]


def box(x, y, w, h, r=2):
    points = []
    for i, (cx, cy) in enumerate(((x+w-r, y+h-r), (x+r, y+h-r), (x+r, y+r), (x+w-r, y+r))):
        points.extend((cx + r*cos((5*i+k)*tau/20), cy + r*sin((5*i+k)*tau/20)) for k in range(6))
    return points + points[:1]


# 顺序与 user/desktop/catalog.at 中的图标号一致。
ICONS = [
    [box(2, 4, 28, 19), [(16, 23), (16, 28)], [(10, 28), (22, 28)]],
    [[(3, 12), (3, 7), (5, 5), (13, 5), (16, 8), (26, 8), (28, 10), (28, 12)],
     [(3, 12), (29, 12), (27, 26), (5, 26), (3, 12)]],
    [[(5, 8), (27, 8)], [(11, 8), (12, 4), (20, 4), (21, 8)],
     [(7, 8), (9, 28), (23, 28), (25, 8)], [(13, 13), (14, 23)], [(19, 13), (18, 23)]],
    [box(3, 4, 26, 24, 4), [(9, 21), (9, 16)], [(16, 21), (16, 10)], [(23, 21), (23, 13)]],
    [box(2, 5, 28, 22, 3), [(8, 11), (13, 16), (8, 21)], [(16, 21), (23, 21)]],
    [[(7, 3), (25, 3), (27, 5), (27, 20), (18, 29), (7, 29), (5, 27), (5, 5), (7, 3)],
     [(18, 29), (18, 20), (27, 20)], [(10, 10), (22, 10)], [(10, 15), (19, 15)]],
    [loop(16, 18, 11), [(13, 3), (19, 3)], [(16, 3), (16, 7)],
     [(24, 10), (27, 7)], [(16, 12), (16, 18), (20, 20)]],
    [box(x, y, 9, 9, 2) for x in (5, 18) for y in (5, 18)],
    [[(16, 6), (25, 15)], [(18, 8), (12, 14), (8, 14), (18, 24), (18, 20), (24, 14)],
     [(13, 19), (7, 25)]],
    [[(9, 16), (23, 16)], [(16, 9), (16, 23)]],
    [[(5, 13), (10, 13), (16, 8), (16, 24), (10, 19), (5, 19), (5, 13)],
     [(21, 13), (27, 19)], [(21, 19), (27, 13)]],
    [[(9, 19), (16, 12), (23, 19)]],
    [loop(16, 16, 5), loop(16, 16, 10),
     *[[(16+10*cos(t*tau/8), 16+10*sin(t*tau/8)),
        (16+13*cos(t*tau/8), 16+13*sin(t*tau/8))] for t in range(8)]],
    [box(4, 6, 24, 22, 3), [(4, 12), (28, 12)], [(10, 4), (10, 8)], [(22, 4), (22, 8)],
     *[[(x, y), (x+2, y)] for x in (9, 15, 21) for y in (17, 22)]],
    [box(6, 3, 20, 26, 3), box(10, 7, 12, 5, 1),
     *[[(x, y), (x+1, y)] for x in (10, 15, 20) for y in (17, 21, 25)]],
    [loop(16, 16, 12), [(4, 16), (28, 16)],
     [(16, 4), (12, 9), (10, 16), (12, 23), (16, 28), (20, 23), (22, 16), (20, 9), (16, 4)]],
]


def masks(size):
    scale = size / 32
    radius = 0.95 * scale
    for paths in ICONS:
        pixels = [0] * (size * size)
        for path in paths:
            for (x, y), (u, v) in zip(path, path[1:]):
                dx, dy = u-x, v-y
                for row in range(max(0, int(min(y, v)*scale)-2), min(size, int(max(y, v)*scale)+3)):
                    for col in range(max(0, int(min(x, u)*scale)-2), min(size, int(max(x, u)*scale)+3)):
                        a, b = (col+.5)/scale-x, (row+.5)/scale-y
                        t = max(0, min(1, (a*dx+b*dy)/(dx*dx+dy*dy)))
                        d = scale*((a-t*dx)**2+(b-t*dy)**2)**.5
                        i = row*size + col
                        pixels[i] = max(pixels[i], min(15, round((radius+.5-d)*15)))
        for start in range(0, len(pixels), 16):
            yield sum(pixels[start+j] << (4*j) for j in range(16))
