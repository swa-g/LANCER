"""Color-coded XYZ reference axes: X=red, Y=green, Z=blue (Z-up world).

Lengths match the environment's defined scale: X/Y (ground/road directions)
run to ±1km, Z (altitude) only to ±100m.
"""

from panda3d.core import LineSegs, NodePath, Vec4

_LENGTH_XY = 1000.0   # 1 km
_LENGTH_Z  = 100.0    # 100 m

_COLOR_X = Vec4(1.0, 0.15, 0.15, 1.0)
_COLOR_Y = Vec4(0.15, 1.0, 0.15, 1.0)
_COLOR_Z = Vec4(0.25, 0.45, 1.0, 1.0)


def build_axes(parent: NodePath) -> NodePath:
    ls = LineSegs("axes")
    ls.setThickness(2.0)

    ls.setColor(_COLOR_X)
    ls.moveTo(-_LENGTH_XY, 0, 0)
    ls.drawTo(_LENGTH_XY, 0, 0)

    ls.setColor(_COLOR_Y)
    ls.moveTo(0, -_LENGTH_XY, 0)
    ls.drawTo(0, _LENGTH_XY, 0)

    ls.setColor(_COLOR_Z)
    ls.moveTo(0, 0, -_LENGTH_Z)
    ls.drawTo(0, 0, _LENGTH_Z)

    np = parent.attachNewNode(ls.create())
    np.setLightOff()
    np.setBin("transparent", 11)
    np.setDepthWrite(False)
    return np
