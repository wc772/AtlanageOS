"""生成 AOS 的两张色阶纹理。每行一扇区，显示时套用当前主题。"""
from math import exp, hypot, sin, cos, tanh


def silk(x, y):
    # 背光丝带：沿每一层的切线弯曲，内侧渐暗，外沿保留细高光。
    value = 3 + 19 * exp(-((x-.72)**2*5 + (y-.78)**2*3))
    for i in range(7):
        a = i / 6
        t = x * 4.7 + a * 2.1
        center = .72 - .45 * a + (.16 + a*.04) * sin(t) - .33 * (x-.52)
        width = .23 + .074*cos(t*1.35)
        s = (center-y)/width
        if s < -.12:
            continue
        beam = 24 + 29*exp(-((x-.83+.08*i)**2)*10)
        weight = .5 + .5*tanh(36*s)
        glow = beam * exp(-s*2.5) + 9*exp(-s*s*750)
        value = value*(1-weight) + (5 + glow + 5*cos(t))*weight
    return value


def summit(x, y):
    distance = hypot((x-.67)*1.6, y-.65)
    value = 13 + 25*(1-y) + 20*exp(-distance*4)
    if distance < .086:
        value = 62
    for i in range(6):
        edge = (.56-.084*i + .093*sin(x*6+i*2.7) + .036*sin(x*18+i)
                + .016*sin(x*44-i*4) + .005*sin(91*x+i))
        if y < edge:
            value = 31 - 5*i + (edge-y)*22 + 3*sin(7*x+i)
    return value


def build():
    return bytes(16 + min(63, max(0, round(fn(x/511, y/319))))
                 for fn in (silk, summit) for y in range(320) for x in range(512))
