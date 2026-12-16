"""Class Widgets 2 插件：课程灵动条 + 全屏手写板后端。"""

import os
import sys

# 旧版主程序（如 2.0.1.0）打包时漏了 sqlite3，先尝试运行时自带的；失败再用插件自带的回退副本。
_LIBS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "libs")
try:
    import sqlite3
except ImportError:
    # 旧版主程序（如 2.0.1.0）打包时漏了 sqlite3，回退到插件自带副本。
    # 注意：cw-plugin-pack 会忽略 *.pyd，所以扩展以 .pyd.bin 存放，运行时手动加载。
    _SQLITE_FB = os.path.join(_LIBS_DIR, "_sqlite3_fallback")
    sys.path.insert(0, _SQLITE_FB)
    _sqlite_ext = os.path.join(_SQLITE_FB, "_sqlite3.pyd.bin")
    if os.path.exists(_sqlite_ext):
        import importlib.util
        from importlib.machinery import ExtensionFileLoader
        _loader = ExtensionFileLoader("_sqlite3", _sqlite_ext)
        _spec = importlib.util.spec_from_loader("_sqlite3", _loader)
        _mod = importlib.util.module_from_spec(_spec)
        sys.modules["_sqlite3"] = _mod
        _loader.exec_module(_mod)
    import sqlite3

import json
import time
import math
import array
import ctypes
import darkdetect
from loguru import logger
from PySide6.QtCore import QObject, QUrl, Slot, Property, Signal, QTimer, QEvent, QPointF, QPoint, QSize, QMetaObject
from PySide6.QtGui import (QGuiApplication, QScreen, QRegion, QCursor,
                           QPainter, QPainterPath, QPainterPathStroker,
                           QPen, QColor, QImage, QPolygonF, QTransform)
from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlComponent
from PySide6.QtQuick import QQuickImageProvider, QQuickItem
from ClassWidgets.SDK import CW2Plugin
from PySide6.QtCore import Qt

# perfect-freehand：随插件打包于 libs/，缺失时回退固定粗细描边。
try:
    sys.path.insert(0, _LIBS_DIR)
    from perfect_freehand import get_stroke
    _HAS_PERFECT_FREEHAND = True
except Exception:
    get_stroke = None
    _HAS_PERFECT_FREEHAND = False

# 深浅色主题跟随 RinUI（Light/Dark/Auto）；无 RinUI 时回退 darkdetect。
try:
    from RinUI.core.theme import ThemeManager as RinThemeManager
    _HAS_RIN_THEME = True
except Exception:
    RinThemeManager = None
    _HAS_RIN_THEME = False


def _rin_theme_color():
    """主程序强调色（RinConfig["theme_color"]）；未初始化时回退 RinUI 默认值。"""
    if not _HAS_RIN_THEME:
        return ""
    try:
        from RinUI.core.config import DEFAULT_CONFIG, RinConfig
        color = RinConfig["theme_color"] or DEFAULT_CONFIG.get("theme_color")
        return color if isinstance(color, str) else ""
    except Exception:
        return ""


def _inject_rin_theme_manager(engine):
    """向插件自建 QML 引擎注入 ThemeManager（须在 engine.load 前），否则强调色退回内置 #00CBD0。"""
    if not _HAS_RIN_THEME:
        return
    try:
        engine.rootContext().setContextProperty("ThemeManager", RinThemeManager())
    except Exception as e:
        plugin_logger.debug(f"注入 RinUI ThemeManager 失败: {e}")


plugin_logger = logger.bind(plugin="lessons-displayer")

# 悬停输入层：整窗透明显示 + 独立输入层承接按钮；勿用 Windows 子类化（与 Qt Quick 输入链冲突）。

class _HoverInputBackend(QObject):
    """输入层的 QML 后端：普通 QObject，@Slot 在新建引擎中最可靠。"""

    def __init__(self, plugin):
        super().__init__()
        self.plugin = plugin

    @Slot(int, int, int)
    def hoverInputClicked(self, x, y, button):
        try:
            p = self.plugin
            if p is not None:
                p._handle_hover_input_click(int(x), int(y), int(button))
        except Exception as e:
            plugin_logger.debug(f"悬停输入层点击处理失败: {e}")

DEFAULT_UI_WIDTH = 100
UI_HEIGHT = 54

# 默认设置；配置文件有对应项则用之，"恢复默认设置" = 删除配置文件。
DEFAULT_SETTINGS = {
    "animation_performance": True,
    "widgets_layer": "follow",
    "countdown_style": "default",
    "auto_close_after_class": False,
    "auto_close_delay": 3,
    "auto_close_unit": "min",
    "device_type": "interactive_panel",
    "special_mode_action": "blackboard",
    "hide_in_mini_mode": False,
    "pen_speed_pressure": True,
    "pen_speed_sensitivity": "standard",
    "undo_max_steps": 30,        # 0 = 关闭撤销
}

SETTINGS_CONFIG_FILENAME = "settings.json"


def _time_to_minutes(time_str: str) -> int:
    """将 "HH:MM" 格式的时间转换为分钟数"""
    h, m = map(int, time_str.split(':'))
    return h * 60 + m


# 笔触颜色：存逻辑名（mono/red/…），显示时按当前模式解析，切换模式即整体换色。
_PEN_COLOR_MAP = {
    "mono":   {"light": "#000000", "dark": "#FFFFFF"},
    "red":    {"light": "#C62828", "dark": "#EF5350"},
    "blue":   {"light": "#1565C0", "dark": "#42A5F5"},
    "green":  {"light": "#2E7D32", "dark": "#66BB6A"},
    "orange": {"light": "#EF6C00", "dark": "#FFA726"},
    "yellow": {"light": "#F9A825", "dark": "#FFEE58"},
    "cyan":   {"light": "#00838F", "dark": "#4DD0E1"},
    "purple": {"light": "#6A1B9A", "dark": "#AB47BC"},
}


def _pen_display_color(logical, light):
    """笔触逻辑颜色名 → 当前模式显示 hex；未知（如旧数据的 hex）原样返回。"""
    entry = _PEN_COLOR_MAP.get(logical)
    if not entry:
        return logical
    return entry["light" if light else "dark"]


# 笔迹几何：向心 Catmull-Rom（α=0.5）→ 三次贝塞尔；均匀参数化在长短段混排时会过冲打结。
_CR_ALPHA = 0.5
# 控制臂圆润度：×1.3 使等距臂长 ≈0.43 弦长（贴合 ~115° 弯道），只放大控制臂、不增采样点。
_CR_ROUNDNESS = 1.3
# 臂长上限 0.70×弦长：兜底"大跳夹极小段"的残留回环。
_CR_ARM_LIMIT = 0.70
# 自适应细分容差（px）：弦到曲线最大偏差 ≤0.25px，直线段 1 步。
_CURVE_TOL = 0.25
# 单段细分步数上限（性能保护）。
_CURVE_MAX_STEPS = 32


def _dedupe_indexed(points, eps=0.02):
    """去掉连续重复点，返回 (pts, idx)；idx 为原点列索引（橡皮切分还原需要）。"""
    pts = []
    idx = []
    for i, p in enumerate(points):
        if pts:
            q = pts[-1]
            if abs(p[0] - q[0]) <= eps and abs(p[1] - q[1]) <= eps:
                continue
        pts.append(p)
        idx.append(i)
    return pts, idx


def _cr_bezier(p0, p1, p2, p3, alpha=_CR_ALPHA):
    """向心 CR：由相邻四点求 p1→p2 段的三次贝塞尔控制点。

    臂长按 _CR_ROUNDNESS 放大后钳制到 _CR_ARM_LIMIT；反向臂改沿弦 1/3，防折返针尖/小环。
    """
    d0 = math.hypot(p1[0] - p0[0], p1[1] - p0[1]) ** alpha or 1e-6
    d1 = math.hypot(p2[0] - p1[0], p2[1] - p1[1]) ** alpha or 1e-6
    d2 = math.hypot(p3[0] - p2[0], p3[1] - p2[1]) ** alpha or 1e-6
    t0 = 0.0
    t1 = t0 + d0
    t2 = t1 + d1
    t3 = t2 + d2
    k = (t2 - t1) / 3.0
    m1x = (p2[0] - p0[0]) / (t2 - t0)
    m1y = (p2[1] - p0[1]) / (t2 - t0)
    m2x = (p3[0] - p1[0]) / (t3 - t1)
    m2y = (p3[1] - p1[1]) / (t3 - t1)
    a1x, a1y = m1x * k * _CR_ROUNDNESS, m1y * k * _CR_ROUNDNESS
    a2x, a2y = m2x * k * _CR_ROUNDNESS, m2y * k * _CR_ROUNDNESS
    # 臂长钳制：保方向、只缩短
    chord_dx = p2[0] - p1[0]
    chord_dy = p2[1] - p1[1]
    chord = math.hypot(chord_dx, chord_dy)
    limit = _CR_ARM_LIMIT * chord
    if limit > 0.0:
        n1 = math.hypot(a1x, a1y)
        if n1 > limit:
            s = limit / n1
            a1x *= s
            a1y *= s
        n2 = math.hypot(a2x, a2y)
        if n2 > limit:
            s = limit / n2
            a2x *= s
            a2y *= s
    # 反向臂修正：臂与弦反向时贝塞尔会折回成针尖/小环（长段夹极短段），改为沿弦 1/3。
    if chord > 1e-9:
        if a1x * chord_dx + a1y * chord_dy < 0.0:
            a1x, a1y = chord_dx / 3.0, chord_dy / 3.0
        if a2x * chord_dx + a2y * chord_dy < 0.0:
            a2x, a2y = chord_dx / 3.0, chord_dy / 3.0
    return ((p1[0] + a1x, p1[1] + a1y), (p2[0] - a2x, p2[1] - a2y))


class _CrSeg:
    """向心 CR 的一段（p1→p2 贝塞尔）及自适应细分步数；i = 段起点在去重点列中的索引。"""
    __slots__ = ("i", "x0", "y0", "c1x", "c1y", "c2x", "c2y", "x1", "y1", "steps")

    def __init__(self, i, p1, c1, c2, p2, steps):
        self.i = i
        self.x0, self.y0 = float(p1[0]), float(p1[1])
        self.c1x, self.c1y = c1
        self.c2x, self.c2y = c2
        self.x1, self.y1 = float(p2[0]), float(p2[1])
        self.steps = steps


def _cr_segments(pts, max_gap=None):
    """把去重点列切成 CR 段列表；max_gap 强制子段长度上限（橡皮逐点判定用）。"""
    n = len(pts)
    segs = []
    for i in range(n - 1):
        p0 = pts[max(0, i - 1)]
        p1 = pts[i]
        p2 = pts[i + 1]
        p3 = pts[min(n - 1, i + 2)]
        c1, c2 = _cr_bezier(p0, p1, p2, p3)
        dx = p2[0] - p1[0]
        dy = p2[1] - p1[1]
        chord = math.hypot(dx, dy)
        steps = 1
        if chord > 1e-6:
            ax = c1[0] - (p1[0] + dx / 3.0)
            ay = c1[1] - (p1[1] + dy / 3.0)
            bx = c2[0] - (p1[0] + dx * 2.0 / 3.0)
            by = c2[1] - (p1[1] + dy * 2.0 / 3.0)
            dev = 0.75 * max(abs(ax * dy - ay * dx),
                             abs(bx * dy - by * dx)) / chord
            if dev > _CURVE_TOL:
                steps = int(math.ceil(math.sqrt(dev / _CURVE_TOL)))
                if steps > _CURVE_MAX_STEPS:
                    steps = _CURVE_MAX_STEPS
        if max_gap and chord > max_gap:
            need = int(math.ceil(chord / max_gap))
            if need > steps:
                steps = need
        segs.append(_CrSeg(i, p1, c1, c2, p2, steps))
    return segs


def _is_degenerate(pts):
    """单点或全部重合（零长度）：Qt 不渲染零长度线段的圆头，需按圆点专门处理。"""
    if len(pts) <= 1:
        return True
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return max(xs) - min(xs) < 0.01 and max(ys) - min(ys) < 0.01


def _stroke_path(points, width):
    """点列 → 向心 CR 平滑的 QPainterPath；退化路径回退为圆点（Qt 不渲染零长度 round cap）。"""
    path = QPainterPath()
    if not points:
        return path
    pts = _dedupe_indexed(points)[0]
    if _is_degenerate(pts):
        r = max(0.5, width / 2.0)
        path.addEllipse(QPointF(pts[0][0], pts[0][1]), r, r)
        return path
    path.moveTo(pts[0][0], pts[0][1])
    for s in _cr_segments(pts):
        path.cubicTo(s.c1x, s.c1y, s.c2x, s.c2y, s.x1, s.y1)
    return path


def _stroke_dense_points_p(points, steps=None):
    """点列按 CR 密集化为 [x,y,p]（压力线性插值），供 perfect-freehand 用。"""
    if not points:
        return []
    raw = [[float(p[0]), float(p[1]),
            float(p[2]) if len(p) > 2 else 0.5] for p in points]
    pts = _dedupe_indexed(raw)[0]
    if _is_degenerate(pts):
        return [list(pts[0])]
    out = [list(pts[0])]
    for s in _cr_segments(pts):
        pa = pts[s.i][2]
        pb = pts[s.i + 1][2]
        n_st = max(1, int(s.steps if steps is None else steps))
        for k in range(1, n_st + 1):
            t = k / n_st
            mt = 1.0 - t
            x = (mt ** 3 * s.x0 + 3 * mt * mt * t * s.c1x
                 + 3 * mt * t * t * s.c2x + t ** 3 * s.x1)
            y = (mt ** 3 * s.y0 + 3 * mt * mt * t * s.c1y
                 + 3 * mt * t * t * s.c2y + t ** 3 * s.y1)
            out.append([x, y, pa + (pb - pa) * t])
    return out


# 无压感设备的速度→压力映射：p = 1 - t^curve，线宽 = width*(0.25 + 0.5p)。
# 三档 curve 统一 0.5；标准档 200~800px/s 即有可见粗细变化（旧值过钝，笔触永远最粗）。
_PEN_SPEED_MAP_CFG = {
    "soft":      {"v_slow": 30.0, "v_fast": 2000.0, "curve": 0.50},
    "standard":  {"v_slow": 20.0, "v_fast": 1100.0, "curve": 0.50},
    "sensitive": {"v_slow": 10.0, "v_fast": 700.0,  "curve": 0.50},
}
_PEN_SPEED_MAP_MIN_P = 0.08   # 最快时的最细压力（线宽系数 0.25+0.5p）
_PEN_SPEED_MAP_EMA = 0.5      # 瞬时速度 EMA 平滑系数
_PEN_START_SAMPLES = 5        # 落笔起始采样帧数


def _pressure_from_speed(speed, sensitivity="standard"):
    """速度 → 压力（0.08~1.0）：soft 更粗、sensitive 更细。"""
    cfg = _PEN_SPEED_MAP_CFG.get(sensitivity, _PEN_SPEED_MAP_CFG["standard"])
    t = (speed - cfg["v_slow"]) / (cfg["v_fast"] - cfg["v_slow"])
    t = 0.0 if t <= 0.0 else (1.0 if t >= 1.0 else t)
    p = 1.0 - (t ** cfg["curve"])
    return _PEN_SPEED_MAP_MIN_P + (1.0 - _PEN_SPEED_MAP_MIN_P) * p


def _pressure_step(state, dist, dt, enabled, sensitivity="standard"):
    """推进一次速度→压力状态（单指/多指共用）；start_win 非 None 表示仍在落笔起始窗口。"""
    inst = (dist / dt) if dt > 0.001 else 0.0
    win = state.get("start_win")
    if win is not None:
        win.append(inst)
        avg = sum(win) / len(win)
        state["speed_ema"] = avg
        if len(win) >= _PEN_START_SAMPLES:
            state["start_win"] = None
        state["last_pressure"] = (_pressure_from_speed(avg, sensitivity)
                                  if enabled else 0.5)
        return state["last_pressure"]
    state["speed_ema"] = (_PEN_SPEED_MAP_EMA * inst
                          + (1.0 - _PEN_SPEED_MAP_EMA) * state["speed_ema"])
    if enabled:
        p = _pressure_from_speed(state["speed_ema"], sensitivity)
        state["last_pressure"] = 0.5 * state["last_pressure"] + 0.5 * p
    else:
        state["last_pressure"] = 0.5
    return state["last_pressure"]


# 圈选路径平滑：抽稀 ≥10px 后按向心 CR 重采样 ≤4px（闭合无接缝）；包围盒任一轴 <40px 不平滑。
_LASSO_SMOOTH_MIN_WH = 40.0
_LASSO_SMOOTH_STEP = 10.0
_LASSO_SMOOTH_MAX_GAP = 4.0


def _smooth_closed_path(points):
    """把闭合鼠标路径平滑成向心 CR 密集折线，返回 (path, applied)；太小/退化原样返回。"""
    if not points:
        return [], False
    pts = [[float(p[0]), float(p[1])] for p in points]
    while len(pts) > 1 and math.hypot(pts[-1][0] - pts[0][0],
                                      pts[-1][1] - pts[0][1]) < 0.01:
        pts.pop()
    if len(pts) < 4:
        return pts, False
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    if (max(xs) - min(xs)) < _LASSO_SMOOTH_MIN_WH \
            or (max(ys) - min(ys)) < _LASSO_SMOOTH_MIN_WH:
        return pts, False
    # ① 按弧长抽稀
    anchors = [pts[0]]
    for p in pts[1:]:
        q = anchors[-1]
        if math.hypot(p[0] - q[0], p[1] - q[1]) >= _LASSO_SMOOTH_STEP:
            anchors.append(p)
    if len(anchors) < 3:
        return pts, False
    # ② 环状扩展：首尾接缝也走 CR
    n = len(anchors)
    ext = [anchors[-1]] + anchors + [anchors[0], anchors[1]]
    out = [anchors[0]]
    for s in _cr_segments(ext):
        if s.i < 1 or s.i > n:
            continue
        chord = math.hypot(s.x1 - s.x0, s.y1 - s.y0)
        steps = s.steps
        if chord > _LASSO_SMOOTH_MAX_GAP:
            need = int(math.ceil(chord / _LASSO_SMOOTH_MAX_GAP))
            if need > steps:
                steps = need
        for k in range(1, steps + 1):
            t = k / steps
            mt = 1.0 - t
            out.append([
                mt ** 3 * s.x0 + 3 * mt * mt * t * s.c1x
                + 3 * mt * t * t * s.c2x + t ** 3 * s.x1,
                mt ** 3 * s.y0 + 3 * mt * mt * t * s.c1y
                + 3 * mt * t * t * s.c2y + t ** 3 * s.y1,
            ])
    while len(out) > 1 and math.hypot(out[-1][0] - out[0][0],
                                      out[-1][1] - out[0][1]) < 0.01:
        out.pop()
    return out, True


# 形状线：数据仍是 op="pen" + style（复用命中/擦除/撤销/图层），几何取首末两点、均匀粗细渲染。
# 虚线/点线是几何连续的一笔：圈选整条命中，橡皮按中心线拦腰切分。
_LINE_SHAPES = ("line", "dash", "dashdot", "wave", "dot", "double",
                "arrow", "dblarrow", "ray", "hatch")
_LINE_SHAPE_NAMES = {"line": "直线", "dash": "虚线", "dashdot": "点虚线",
                     "wave": "波浪线", "dot": "点状虚线", "double": "双实线",
                     "arrow": "箭头", "dblarrow": "双向箭头",
                     "ray": "光线", "hatch": "剖面线"}

# 坐标系：每根轴 = 一笔 style="arrow" 的箭头线，同组带同一 grp（整组选中/一次撤销）。
# planeaxes 一步（按下=原点）；spaceaxes 两步（先 xy 平面矩形，再拖升维手柄画 z 轴）。
_AXIS_MENU_KINDS = ("planeaxes", "spaceaxes")
_AXIS_KIND_NAMES = {"planeaxes": "平面直角坐标系",
                    "spaceaxes": "空间直角坐标系"}
_AXIS_ARROW_STYLE = "arrow"       # 轴笔划样式（直线菜单的箭头）
_AXIS_MIN_LEN = 12.0              # 轴太短视为误触（px）

# 图形：一笔 op="pen" + style="fig:<kind>"，points = 闭合轮廓顶点列（首尾同点）；
# 橡皮切出的碎片即该点列的子序列（开链），直接按折线画。图形不支持改线型。
_SHAPE_KINDS = ("tri", "rtri", "rect", "pent", "hex", "oct", "star", "circle",
                "sector", "ellipse", "hyp", "para", "polfree")
_SHAPE_KIND_NAMES = {"tri": "等腰三角", "rtri": "直角三角", "rect": "矩形",
                     "pent": "五边形", "hex": "六边形", "oct": "八边形",
                     "star": "星形", "circle": "圆", "sector": "扇形",
                     "ellipse": "椭圆", "hyp": "双曲线", "para": "抛物线",
                     "polfree": "多边形随心画"}
# 立体图形：独立菜单页，但入参仍走同一套（style = id）；绘制机制见下方"立体图形"一节。
_SOLID_MENU_KINDS = ("triprism", "quadprism", "cylinder",
                     "tripyramid", "quadpyramid", "cone",
                     "trifrustum", "quadfrustum", "conefrustum", "sphere")
# 吸附提示名（吸附时图形必为等边）；"hypas"/"para2" 等是仅用于提示的伪 id。
_FIG_SNAP_NAMES = {"tri": "等边三角形", "rect": "正方形", "pent": "正五边形",
                   "hex": "正六边形", "oct": "正八边形", "star": "正星形",
                   "circle": "正圆", "ellipse": "焦点", "hyp": "焦点",
                   "hypas": "渐近线", "ellipse2": "双焦半径", "para2": "焦准距线段",
                   "sector": "扇半径",
                   "axiseq": "x、y 轴等长", "axiseqz": "z、y 轴等长",
                   "cube": "正六面体",
                   "tetra": "正四面体",
                   "polfree": "闭合形状",
                   # 立体图形第一阶段主提示固定为"底面"
                   "solidbase": "底面",
                   # 画圆/画球时主提示固定为"半径"
                   "radius": "半径",
                   "pfeq": "等长", "pfpara": "平行",
                   # sector2 的文字是动态"圆心角 xx°"
                   "rtri45": "等腰直角三角形", "rtri30": "30° 直角三角形",
                   "rtri60": "60° 直角三角形"}
# 横平竖直吸附的第二提示："h"=水平排列、"v"=竖直排列。
_FIG_ALIGN_NAMES = {"h": "水平排列", "v": "竖直排列", "eq": "等长"}
# 线型笔的横平竖直提示（与图形共用 _fig_align，只换措词）。
_LINE_ALIGN_NAMES = {"h": "水平", "v": "竖直", "eq": "等长"}
# 第二提示左侧小图标 id（左右/上下箭头）。
_FIG_ALIGN_ICONS = {"h": "alignh", "v": "alignv", "eq": "pfeq"}
# 仅用于提示文字/小图标的伪 id（不在菜单、不参与吸附）。
_FIG_HINT_KINDS = ("hypas", "ellipse2", "para2", "sector", "sector2",
                   "pfeq", "pfpara", "rtri30", "rtri45", "rtri60",
                   "solidbase", "radius", "cube", "tetra", "solidright",
                   "axiseq", "axiseqz")
# "直X柱/直X锥/直X台"提示的特例（三棱台升维出的是三棱锥）。
_FIG_SOLIDRIGHT_KINDS = {"trifrustum": "tripyramid",
                         "quadfrustum": "quadpyramid",
                         "conefrustum": "cone"}
# 直角三角的特殊角射线（吸中 45° 即等腰直角三角形）。
_RTRI_RAYS = ((30.0, "rtri30"), (45.0, "rtri45"), (60.0, "rtri60"))
# 提示胶囊小图标的长宽比（按射线角度）。
_FIG_RAY_ASPECTS = {"rtri30": 1.0 / math.tan(math.radians(30.0)),
                    "rtri45": 1.0,
                    "rtri60": 1.0 / math.tan(math.radians(60.0))}
_FIG_PREFIX = "fig:"
# 双曲线存 4 笔（两支线 + 两渐近线）、抛物线存 2 笔（曲线 + 准线）；_figure_of 必须认这些非菜单 id。
_HYP_STYLE_BRANCH = "fig:hypb"
_HYP_STYLE_ASYM = "fig:hypa"
_PARA_STYLE_CURVE = "fig:para"
_PARA_STYLE_DIRECTRIX = "fig:parad"
_FIG_EXTRA_KINDS = ("hypb", "hypa", "parad")
# 圆轮廓段数（弦高误差 <0.4px，肉眼看不出多边形）。
_CIRCLE_SEGS = 128
# 椭圆轮廓段数；_ELLIPSE_MIN_B = 第一阶段默认半短轴下限（px）。
_ELLIPSE_SEGS = 128
_ELLIPSE_MIN_B = 24.0
# 双曲线单支单侧采样段数。
_HYP_SEGS = 40
# 渐近线与实轴夹角容许范围（防退化）：取很小，端点才贴着鼠标。
_HYP_ANGLE_MIN = math.radians(1.5)
_HYP_ANGLE_MAX = math.radians(88.5)
# 支线绘制范围 = 与渐近线端点等距（同一圆上）；只留极小下限防 T=0。
_HYP_EXT_MIN_A = 1.01
# 抛物线：采样段数；绘制范围 X = _PARA_EXT*p（p = 顶点→焦点）。
_PARA_SEGS = 80
_PARA_EXT = 2.0
# 头部点：存盘点列最前、不属于轮廓（圆心/两焦点/焦点）。
_FIG_HEAD_PTS = {"circle": 1, "sector": 1, "ellipse": 2, "hyp": 2, "hypb": 2, "para": 1}
# 开链图形的点数（完整性按点数精确匹对，碎片点数必然更少）。
_FIG_OPEN_KINDS = ("hypb", "para")
_FIG_OPEN_BODY_PTS = {"hypb": 2 * _HYP_SEGS + 1, "para": _PARA_SEGS + 1}
# 需要虚线轮廓的图形（渐近线/准线）。
_FIG_DASHED = ("hypa", "parad")


def _fig_dashed(fig):
    """该图形笔划是否虚线：渐近线/准线 + 立体图形被遮挡棱。"""
    return fig in _FIG_DASHED or bool(_solid_of(fig)[0]) and _solid_of(fig)[1]
# 图案位置依赖的笔划（虚线/点/箭头/梳齿/波浪/渐近线）：片段必须带 pat（基准轴 = 擦除前原线两端）。
_PATTERN_STYLES = ("dash", "dashdot", "dot", "wave", "arrow", "dblarrow", "ray",
                   "hatch", _FIG_PREFIX + "hypa", _FIG_PREFIX + "parad")


def _is_pattern_style(style):
    """该 style 图案是否位置依赖（橡皮碎片要带 pat）；被遮挡棱也算。"""
    st = style or ""
    if st in _PATTERN_STYLES:
        return True
    return st.startswith(_FIG_PREFIX) and _solid_of(st[len(_FIG_PREFIX):])[1]
# 两阶段图形第一阶段最短焦点距（px）。
_ELLIPSE_MIN_C = 6.0
# 两阶段图形的 id（endLine 松手后进入第二阶段、不提交）。
_TWO_STAGE_FIGS = ("ellipse", "hyp")
# 需要第二阶段拖探针/手柄的图形。
_STAGE_FIGS = ("ellipse", "hyp", "sector")
# 扇形半径下限（px）与默认圆心角。
_SECTOR_MIN_R = 12.0
_SECTOR_DEFAULT_DEG = 90.0
# 扇形圆心角下限（°）：小于 1° 时取 1°。
_SECTOR_MIN_DEG = 1.0
# 扇形圆心角吸附候选（30°/45° 倍数，带符号可 >180°）。
_SECTOR_SNAP_DEGS = tuple(sorted({d for _k in (30, 45) for d in range(_k, 360, _k)}))

# 多边形随心画（fig:polfree）：逐条边绘制。
# 第一条边横平竖直吸附；之后按内角 30°/45° 倍数吸附；靠近未闭合端点时吸附闭合；
# 未闭合就切工具/改选形状时自动闭合缺口后提交。
_PF_MIN_EDGE = 4.0       # 首边短于此视为误触（px）
_PF_MIN_STEP = 3.0       # 后续边短于此视为误触（px）
# 内角吸附候选（30°/45° 倍数，≤180°）。
_PF_ANGLE_DEGS = tuple(sorted({d for _k in (30, 45) for d in range(_k, 181, _k)}))
# 内角提示锚点：角平分线上、距顶点固定 28px。
_PF_HINT_R = 28.0
# 缺口连线吸附的最大位移（px）；近平行两线的交点会跑到极远，必须丢弃。
_PF_GAP_SNAP_MAX = 32.0


def _figure_of(stroke):
    """取图形笔划的图形 id（手写笔/线条返回 ""）。"""
    st = stroke.get("style") or ""
    if not st.startswith(_FIG_PREFIX):
        return ""
    k = st[len(_FIG_PREFIX):]
    if k in _SHAPE_KINDS or k in _FIG_EXTRA_KINDS or _solid_of(k)[0]:
        return k
    return ""


def _is_shape_stroke(stroke):
    """是否矢量形状（线型线或图形）：均匀粗细，不走速度变粗细与 CR 平滑。"""
    return bool(_line_style_of(stroke) or _figure_of(stroke))


def _pat_json(pat):
    """pat → 存库 JSON；空/非法返回 ""。"""
    if not pat:
        return ""
    try:
        vals = [_q2(v) for v in pat]
    except Exception:
        return ""
    return json.dumps(vals[:4]) if len(vals) >= 4 else ""


# 落盘精度：坐标取 2 位小数（去掉浮点噪声）；只在落盘层取整，内存几何保持全精度。
_POINT_DECIMALS = 2


def _q2(v):
    """坐标取 2 位小数；-0.0 归一为 0.0（避免存出 "-0.0"）。"""
    try:
        r = round(float(v), _POINT_DECIMALS)
    except Exception:
        return 0.0
    return 0.0 if r == 0 else r


def _q_pts(points):
    """点列 x,y 取 2 位小数（pressure 不动）。"""
    out = []
    for p in points or []:
        try:
            q = [_q2(p[0]), _q2(p[1])]
            if len(p) > 2:
                q.extend(float(v) for v in p[2:])
        except Exception:
            continue
        out.append(q)
    return out


def _snap_stroke(s):
    """整笔快照（撤销用）：必须带 pat/grp；新增笔划字段也要加在这里。"""
    out = {"op": s.get("op", "pen"), "color": s.get("color", ""),
           "width": float(s.get("width", 4.0)), "style": s.get("style", ""),
           "points": [list(p) for p in (s.get("points") or [])]}
    if s.get("pat"):
        out["pat"] = [float(v) for v in s["pat"]]
    if s.get("grp"):
        out["grp"] = str(s["grp"])
    return out


def _set_grp(stroke, grp):
    """写入/清除分组 id（空则删键）。"""
    if grp:
        stroke["grp"] = str(grp)
    else:
        stroke.pop("grp", None)


_GRP_SEQ = 0


def _new_grp():
    """生成进程内唯一的分组 id。"""
    global _GRP_SEQ
    _GRP_SEQ += 1
    return "%x-%x" % (time.time_ns() & 0xFFFFFFFFFFFF, _GRP_SEQ)


def _set_pat(stroke, pat):
    """写入/清除图案基准轴。"""
    if pat and len(pat) >= 4:
        stroke["pat"] = [float(v) for v in pat]
    else:
        stroke.pop("pat", None)


def _map_pat(stroke, fn):
    """按同一映射变换 pat（移动/缩放/旋转后图案跟着走）。"""
    p = stroke.get("pat")
    if not p or len(p) < 4:
        return None
    a = fn(float(p[0]), float(p[1]))
    b = fn(float(p[2]), float(p[3]))
    return [float(a[0]), float(a[1]), float(b[0]), float(b[1])]


# 正多边形顶点数 / 起始角（度），决定朝向；QML 侧 ShapeIconPreview.qml 同值。
_FIG_POLY_N_START = {
    "pent": (5, -90.0),     # 尖顶
    "hex": (6, 0.0),        # 平顶（上下对边横着）
    "oct": (8, 22.5),       # 上下水平边、左右竖直边
}
# 五角星内外半径比 = cos72°/cos36° ≈ 0.382。
_STAR_INNER_RATIO = math.cos(math.radians(72.0)) / math.cos(math.radians(36.0))


def _figure_unit_polygon(kind):
    """图形的单位轮廓顶点（外接圆半径 1）；_figure_points / _figure_aspect 共用。

    QML 侧 ShapeIconPreview.qml 是镜像副本，两处必须同步。
    """
    if kind == "star":
        out = []
        for i in range(5):
            a = math.radians(-90.0 + 72.0 * i)
            out.append((math.cos(a), math.sin(a)))
            b = math.radians(-90.0 + 72.0 * i + 36.0)
            out.append((math.cos(b) * _STAR_INNER_RATIO,
                        math.sin(b) * _STAR_INNER_RATIO))
        return out
    if kind == "circle":
        return [(math.cos(2.0 * math.pi * i / _CIRCLE_SEGS),
                 math.sin(2.0 * math.pi * i / _CIRCLE_SEGS))
                for i in range(_CIRCLE_SEGS)]
    if kind == "ellipse":
        # 椭圆不参与等边吸附 → 单位圆兜底
        return [(math.cos(2.0 * math.pi * i / _CIRCLE_SEGS),
                 math.sin(2.0 * math.pi * i / _CIRCLE_SEGS))
                for i in range(_CIRCLE_SEGS)]
    if kind == "rtri":
        # 直角三角：直角顶点在左下，两直角边为辅助矩形的底边与左边（1:1 即等腰直角）。
        return [(0.0, 1.0), (1.0, 1.0), (0.0, 0.0)]
    if kind == "sector":
        # 扇形不用辅助矩形（圆心 + 半径 + 圆心角）→ 给一个 90° 单位扇形供通用工具使用
        return [(math.cos(math.radians(-90.0 * i / 8.0)),
                 math.sin(math.radians(-90.0 * i / 8.0))) for i in range(9)]
    if kind == "polfree":
        # 多边形随心画的小图标：取用户实际画出的 5 顶点（已归一化到 0..1）。
        return [(0.2042, 1.0), (0.7538, 1.0), (1.0, 0.5303), (0.0, 0.0), (0.3016, 0.4867)]
    if kind in ("hyp", "para") + _FIG_EXTRA_KINDS:
        # 双曲线/抛物线同样不靠辅助矩形（由焦点 + 探针定形）→ 单位圆供通用工具使用
        return [(math.cos(2.0 * math.pi * i / _CIRCLE_SEGS),
                 math.sin(2.0 * math.pi * i / _CIRCLE_SEGS))
                for i in range(_CIRCLE_SEGS)]
    n, start = _FIG_POLY_N_START.get(kind, (6, 0.0))
    return [(math.cos(math.radians(start + 360.0 * i / n)),
             math.sin(math.radians(start + 360.0 * i / n))) for i in range(n)]


def _figure_aspect(kind):
    """等边吸附所需的辅助矩形长宽比 w/h（三角形 = 2/√3，其余取单位轮廓包围盒比）。"""
    if kind == "rect":
        return 1.0
    if kind == "tri":
        return 2.0 / math.sqrt(3.0)
    if kind == "circle":
        return 1.0
    if kind == "ellipse":
        return 1.0
    if kind in ("hyp", "para") + _FIG_EXTRA_KINDS:
        return 1.0
    raw = _figure_unit_polygon(kind)
    xs = [p[0] for p in raw]
    ys = [p[1] for p in raw]
    spanx = max(xs) - min(xs)
    spany = max(ys) - min(ys)
    return spanx / spany if spany > 1e-9 else 1.0


def _figure_points(kind, x0, y0, x1, y1):
    """由起终点辅助矩形生成图形闭合轮廓（首尾同点）。

    圆以起点为圆心、半径为起终点距离；其余图形内接辅助矩形。
    """
    l, r = min(x0, x1), max(x0, x1)
    t, b = min(y0, y1), max(y0, y1)
    cx, cy = (l + r) / 2.0, (t + b) / 2.0
    if kind == "circle":
        ox, oy = float(x0), float(y0)
        rr = math.hypot(float(x1) - ox, float(y1) - oy)
        loop = [[ox + rr * math.cos(2.0 * math.pi * i / _CIRCLE_SEGS),
                 oy + rr * math.sin(2.0 * math.pi * i / _CIRCLE_SEGS)]
                for i in range(_CIRCLE_SEGS)]
        loop.append(list(loop[0]))                     # 显式闭合
        return [[ox, oy]] + loop                       # 首点 = 圆心
    if kind in _TWO_STAGE_FIGS:
        # 两阶段图形：起点=重心、终点=焦点；第一阶段只存两焦点，不画轮廓。
        ox, oy = float(x0), float(y0)
        f1 = (float(x1), float(y1))
        f2 = (2.0 * ox - f1[0], 2.0 * oy - f1[1])
        return [[f1[0], f1[1]], [f2[0], f2[1]]]
    if kind == "para":
        # 抛物线一步成形：起点=顶点（焦准距线段中点）、终点=焦点；点列=[焦点]+曲线开链。
        return _parabola_figure_strokes(x0, y0, x1, y1)[0]["points"]
    if kind == "sector":
        # 扇形两阶段：起点=圆心、终点=第一半径端点；轮廓在第二阶段生成。
        return [[float(x0), float(y0)], [float(x1), float(y1)]]
    if kind == "rect":
        loop = [[l, t], [r, t], [r, b], [l, b]]
    elif kind == "tri":
        loop = [[cx, t], [r, b], [l, b]]
    elif kind == "rtri":
        # 直角三角一步成形：起点=直角顶点，两直角边朝终点所在象限。
        dx_, dy_ = float(x1) - float(x0), float(y1) - float(y0)
        loop = [[float(x0), float(y0)], [float(x0) + dx_, float(y0)],
                [float(x0), float(y0) + dy_]]
    else:
        raw = _figure_unit_polygon(kind)
        n = len(raw)
        xs = [p[0] for p in raw]
        ys = [p[1] for p in raw]
        spanx = max(xs) - min(xs)
        spany = max(ys) - min(ys)
        scx = (r - l) / spanx if spanx > 1e-9 else 1.0
        scy = (b - t) / spany if spany > 1e-9 else 1.0
        loop = [[l + (px - min(xs)) * scx, t + (py - min(ys)) * scy] for px, py in raw]
    loop = [[float(px), float(py)] for px, py in loop]
    loop.append(list(loop[0]))          # 闭合（首尾同点）
    return loop


_FIG_SNAP_PX = 12.0     # 图形绘制的"等边吸附"阈值（px）：鼠标离可等边直线多近就吸附
_ASPECT_SNAP_PX = 12.0  # 四角缩放的"等比例缩放直线"吸附阈值（px）
_ASPECT_GUIDE_EXT = 56.0   # 等比例缩放直线在吸附点之后再延伸的长度（与图形吸附一致）


def _same_pt(a, b, eps=1e-6):
    """两点坐标是否重合（只比 x/y，忽略压力分量）——闭合轮廓/圆心判定用。"""
    if not a or not b:
        return False
    return abs(float(a[0]) - float(b[0])) <= eps and abs(float(a[1]) - float(b[1])) <= eps


def _ellipse_outline(cx, cy, a, b, ux=1.0, uy=0.0):
    """椭圆闭合轮廓（首尾同点）：中心、半长/短轴、长轴方向。"""
    px, py = -uy, ux                    # 长轴法向 = 短轴方向
    pts = []
    for i in range(_ELLIPSE_SEGS):
        t = 2.0 * math.pi * i / _ELLIPSE_SEGS
        ca, sa = math.cos(t), math.sin(t)
        pts.append([cx + a * ca * ux + b * sa * px,
                    cy + a * ca * uy + b * sa * py])
    pts.append(list(pts[0]))            # 闭合（首尾同点）
    return pts


def _ellipse_axes(f1, f2, probe):
    """由两焦点 + 探针解椭圆参数：2a = |P−F1|+|P−F2|，b = √(a²−c²)；a 夹到 ≥c 防负 b。"""
    cx, cy = (f1[0] + f2[0]) / 2.0, (f1[1] + f2[1]) / 2.0
    vx, vy = f2[0] - f1[0], f2[1] - f1[1]
    c = math.hypot(vx, vy) / 2.0
    if c > 1e-6:
        ux, uy = vx / (2.0 * c), vy / (2.0 * c)
    else:
        ux, uy = 1.0, 0.0
    s = (math.hypot(probe[0] - f1[0], probe[1] - f1[1])
         + math.hypot(probe[0] - f2[0], probe[1] - f2[1]))
    a = max(s / 2.0, c)
    b = math.sqrt(max(0.0, a * a - c * c))
    return cx, cy, a, b, ux, uy


def _ellipse_figure_points(f1, f2, probe):
    """椭圆存盘点列 = **[F1, F2] + 闭合轮廓**（前两点是两焦点，不进轮廓，见 `_fig_ink_pts`）。"""
    cx, cy, a, b, ux, uy = _ellipse_axes(f1, f2, probe)
    return [[float(f1[0]), float(f1[1])], [float(f2[0]), float(f2[1])]] \
        + _ellipse_outline(cx, cy, a, b, ux, uy)


def _ellipse_default_probe(cx, cy, f1):
    """第一阶段默认探针：短轴方向、半短轴 = max(c, _ELLIPSE_MIN_B)。"""
    c = math.hypot(f1[0] - cx, f1[1] - cy)
    if c > 1e-6:
        ux, uy = (f1[0] - cx) / c, (f1[1] - cy) / c
    else:
        ux, uy = 1.0, 0.0
    b0 = max(c, _ELLIPSE_MIN_B)
    return (cx - uy * b0, cy + ux * b0)


def _hyp_axis(f1, f2):
    """两焦点 → (重心, 半焦距, 实轴单位向量)；重合时取水平。"""
    cx, cy = (f1[0] + f2[0]) / 2.0, (f1[1] + f2[1]) / 2.0
    vx, vy = f2[0] - f1[0], f2[1] - f1[1]
    dv = math.hypot(vx, vy)
    c = max(dv / 2.0, _ELLIPSE_MIN_C)
    ux, uy = (vx / (2.0 * c), vy / (2.0 * c)) if dv > 1e-6 else (1.0, 0.0)
    return cx, cy, c, ux, uy


def _hyp_clamped_probe(f1, f2, probe):
    """把探针方向夹到 _HYP_ANGLE_MIN..MAX（只转方向、保留长度）；渐近线/引导线必须用它。"""
    cx, cy, _c, ux, uy = _hyp_axis(f1, f2)
    nx, ny = -uy, ux
    dx, dy = float(probe[0]) - cx, float(probe[1]) - cy
    px = dx * ux + dy * uy
    py = dx * nx + dy * ny
    r = math.hypot(px, py)
    if r <= 1e-9:
        return cx + ux, cy + uy               # 退化：给一个沿实轴的单位探针
    ang = math.atan2(abs(py), abs(px))
    ang_c = min(max(ang, _HYP_ANGLE_MIN), _HYP_ANGLE_MAX)
    if abs(ang_c - ang) <= 1e-12:
        return float(probe[0]), float(probe[1])
    lx = r * math.cos(ang_c)
    ly = r * math.sin(ang_c)
    if px < 0.0:
        lx = -lx
    if py < 0.0:
        ly = -ly
    return cx + lx * ux + ly * nx, cy + lx * uy + ly * ny


def _hyperbola_params(f1, f2, probe):
    """由两焦点 + 探针解双曲线参数 (cx,cy,a,b,ux,uy,X)。

    探针方向定 a/b；X = 支线绘制范围，使支线末端与渐近线端点落在同一圆上。
    """
    cx, cy, c, ux, uy = _hyp_axis(f1, f2)
    nx, ny = -uy, ux                       # 虚轴方向
    cp = _hyp_clamped_probe(f1, f2, probe)  # 已夹好的探针（渐近线/引导线同用）
    dx, dy = cp[0] - cx, cp[1] - cy
    px = dx * ux + dy * uy
    py = dx * nx + dy * ny
    ang_c = math.atan2(abs(py), abs(px))
    a = c * math.cos(ang_c)
    b = c * math.sin(ang_c)
    half = math.hypot(dx, dy)              # 渐近线半段长 = 探针到重心的距离
    X = math.hypot(half * math.cos(ang_c), a * math.sin(ang_c))
    X = max(a * _HYP_EXT_MIN_A, X)
    return cx, cy, a, b, ux, uy, X


def _hyp_branch_points(cx, cy, a, b, ux, uy, X, side):
    """双曲线一支的开链点列（x=a·cosh t、y=b·sinh t，过顶点连成一支）。"""
    nx, ny = -uy, ux
    T = math.acosh(max(1.0, X / max(a, 1e-9)))
    n = _HYP_SEGS
    out = []
    for i in range(n + 1):                 # 上半支（t: T→0）
        t = T * (1.0 - i / float(n))
        x, y = a * math.cosh(t), b * math.sinh(t)
        out.append([cx + side * x * ux + y * nx, cy + side * x * uy + y * ny])
    for i in range(1, n + 1):              # 下半支（t: 0→T，跳过顶点）
        t = T * i / float(n)
        x, y = a * math.cosh(t), -b * math.sinh(t)
        out.append([cx + side * x * ux + y * nx, cy + side * x * uy + y * ny])
    return out


def _hyp_asymptote_points(cx, cy, ux, uy, probe, side):
    """一条渐近线的两端点（过重心、关于重心对称；side<0 取关于实轴的镜像）。"""
    dx, dy = probe[0] - cx, probe[1] - cy
    if side < 0:
        nx, ny = -uy, ux
        along = dx * ux + dy * uy
        perp = dx * nx + dy * ny
        dx, dy = along * ux - perp * nx, along * uy - perp * ny
    return [[cx + dx, cy + dy], [cx - dx, cy - dy]]


def _hyperbola_figure_strokes(f1, f2, probe):
    """双曲线 = 4 笔（两支线 + 两渐近线）；渐近线必须用夹好的探针，否则支线会跑出渐近线。"""
    cx, cy, a, b, ux, uy, X = _hyperbola_params(f1, f2, probe)
    cp = _hyp_clamped_probe(f1, f2, probe)
    head = [[float(f1[0]), float(f1[1])], [float(f2[0]), float(f2[1])]]
    out = []
    for side in (1.0, -1.0):
        out.append({"op": "pen", "style": _HYP_STYLE_BRANCH,
                    "points": [list(p) for p in head]
                    + _hyp_branch_points(cx, cy, a, b, ux, uy, X, side)})
    for side in (1.0, -1.0):
        out.append({"op": "pen", "style": _HYP_STYLE_ASYM,
                    "points": _hyp_asymptote_points(cx, cy, ux, uy, cp, side)})
    return out


def _parabola_params(vx, vy, fx, fy):
    """由顶点 V 与焦点 F 解抛物线：u = V→F 单位向量、p = |F−V|、X = _PARA_EXT*p。"""
    dx, dy = float(fx) - float(vx), float(fy) - float(vy)
    p = math.hypot(dx, dy)
    ux, uy = (dx / p, dy / p) if p > 1e-9 else (1.0, 0.0)
    return float(vx), float(vy), ux, uy, p, _PARA_EXT * p


def _parabola_curve_points(vx, vy, ux, uy, p, X):
    """抛物线曲线开链（参数 m 均匀采样：x=p·m²、y=2p·m，顶点处不扎堆）。"""
    if p <= 1e-9:
        return [[float(vx), float(vy)]]
    nx, ny = -uy, ux
    m_max = math.sqrt(max(0.0, X / p))
    n = _PARA_SEGS
    out = []
    for i in range(n + 1):
        m = -m_max + 2.0 * m_max * i / float(n)
        x, y = p * m * m, 2.0 * p * m
        out.append([vx + x * ux + y * nx, vy + x * uy + y * ny])
    return out


def _parabola_figure_strokes(vx, vy, fx, fy):
    """抛物线 = 2 笔（曲线，头部点=焦点 + 准线，虚线）；准线长度与曲线末端齐平。"""
    vx, vy, ux, uy, p, X = _parabola_params(vx, vy, fx, fy)
    nx, ny = -uy, ux
    half = 2.0 * math.sqrt(max(0.0, p * X))
    foot_x, foot_y = vx - p * ux, vy - p * uy           # 准足（准线与对称轴的交点）
    return [
        {"op": "pen", "style": _PARA_STYLE_CURVE,
         "points": [[float(fx), float(fy)]]
         + _parabola_curve_points(vx, vy, ux, uy, p, X)},
        {"op": "pen", "style": _PARA_STYLE_DIRECTRIX,
         "points": [[foot_x + half * nx, foot_y + half * ny],
                    [foot_x - half * nx, foot_y - half * ny]]},
    ]


def _hyp_default_probe(cx, cy, f1):
    """双曲线第二阶段的默认探针：渐近线取 45°（b/a = 1，最"标准"的双曲线形状）。"""
    c = math.hypot(f1[0] - cx, f1[1] - cy)
    if c > 1e-6:
        ux, uy = (f1[0] - cx) / c, (f1[1] - cy) / c
    else:
        ux, uy = 1.0, 0.0
    nx, ny = -uy, ux
    a = max(c, 1e-6) / math.sqrt(2.0)
    return (cx + a * ux + a * nx, cy + a * uy + a * ny)


def _fig_stage1(kind, pts):
    """是否两阶段图形的第一阶段（只有两焦点）；残段不能当第一阶段，否则会静默不画。"""
    n = _FIG_HEAD_PTS.get(kind, 0)
    return bool(n) and kind in _TWO_STAGE_FIGS and len(pts) <= n


def _fig_head_valid(kind, pts):
    """头部点是否有效（= 完整图形，不是橡皮碎片）。

    闭合图形要求首尾同点且 ≥3 点；开链图形按点数精确匹对。
    """
    n = _FIG_HEAD_PTS.get(kind, 0)
    if n <= 0 or len(pts) <= n:
        return False
    if kind in _FIG_OPEN_KINDS:
        return len(pts) == n + _FIG_OPEN_BODY_PTS.get(kind, -1)
    return len(pts) >= n + 3 and _same_pt(pts[n], pts[-1])


def _fig_ink_pts(kind, pts):
    """图形用于绘制/判定的点列（去掉头部点）；第一阶段返回空，碎片原样返回。"""
    n = _FIG_HEAD_PTS.get(kind, 0)
    if n <= 0 or not pts:
        return pts
    if _fig_stage1(kind, pts):
        return []
    if _fig_head_valid(kind, pts):
        return pts[n:]
    return pts


def _fig_head_pts(kind, pts):
    """图形的头部点（圆心 / 两焦点）——仅当是**完整图形**时才有效，碎片返回空。"""
    n = _FIG_HEAD_PTS.get(kind, 0)
    if n <= 0 or not pts:
        return []
    if _fig_stage1(kind, pts):
        return pts
    if kind == "sector" and len(pts) == 2:
        # 扇形只有一条半径的中间态：首点 = 圆心。
        return pts[:1]
    if not _fig_head_valid(kind, pts):
        return []
    return pts[:n]


def _fig_has_center(kind, pts):
    """该图形笔划是否带"头部点"（= 完整图形：首点为圆心/两焦点且轮廓闭合）。"""
    return bool(_fig_head_pts(kind, pts))


# ========== 立体图形（斜二测 / 正等测）==========
# 左手系：xOy 水平底面、z 向上；3D→纸面为线性投影，底面平面内可逆（"真等边/正圆"成立）；
# 视线 = 投影零空间方向，面朝前 ⇔ 外向法向·视线 < 0。
# 两阶段：先画底面（复用平面图形），再拖升维手柄画第二个面；一个立体 = 多笔（可见棱实线 +
# 被遮挡棱虚线 style=fig:<kind>h），同组带 grp；被橡皮切分时清空分组。
_SOLID_K = 0.5 * math.cos(math.radians(45.0))   # 斜二测投影系数（0.5 = 折半、45° = 斜轴倾角）
_SOLID_MIN_H = 6.0            # 升维高度下限（px）：小于它视为误触/退化
_SOLID_DEFAULT_H_K = 1.6      # 未拖过探针时的默认高度 = 底面外接尺度 × 该系数
_SOLID_HIDDEN_SUFFIX = "h"    # 被遮挡棱的 style 后缀：fig:triprismh
# 测画方式："iso" 正等测（底面圆投影椭圆长短轴 4:√2）、"oblique" 斜二测。
# 仅圆柱/圆锥/圆台可选，其余固定斜二测；球固定正等测。
_SOLID_PROJ_NAMES = {"iso": "正等测", "oblique": "斜二测"}
_SOLID_PROJ_KINDS = ("iso", "oblique")
_SOLID_PROJ_DEFAULT = "iso"       # 默认正等测
_SOLID_PROJ_CHOOSABLE = ("cylinder", "cone", "conefrustum")
_SOLID_PROJ_FIXED = "oblique"
# 球固定用正等测。
_SOLID_PROJ_FIXED_BY_KIND = {"sphere": "iso"}
# 立体图形注册表（形状引擎由下方 _register_solid 登记）。
_SOLID_KIND_NAMES = {}        # id -> 菜单名
_SOLID_BASE_KIND = {}         # id -> 底面画法（平面图形 id：复用其轮廓/等边吸附/提示）
_SOLID_ENGINES = {}           # id -> callable(base_pts, height, mode) -> (verts3, faces)
_SOLID_KINDS = []             # 注册顺序（= 菜单顺序）
# 各底面画法的顶点数（circle = 圆的采样点数）。
_SOLID_BASE_VERTS = {"tri": 3, "rtri": 3, "rect": 4,
                     "pent": 5, "hex": 6, "oct": 8,
                     "circle": _CIRCLE_SEGS}
# 侧面光滑的立体（圆柱/圆锥）：可见性不能按相邻面分类，走专用笔划构造。
_SOLID_SMOOTH_KINDS = ("cylinder", "cone")
_SOLID_CONE_KINDS = ("cone",)
# 球：一步成型（拖拽=投影半径），完全走专用构造，不进两阶段机制。
_SOLID_SPHERE_KINDS = ("sphere",)
# 画球/画圆的最短半径（px）
_SPHERE_MIN_R = 4.0
# 台体（三/四棱台、圆台）：三步——底面 → 升维出锥体 → 用平行底面截锥得顶面。
# 剪裁比 ρ：顶面 = 顶点 + ρ·(底面 − 顶点)，ρ=1 等于底面、ρ=0 收成顶点。
_SOLID_FRUSTUM_KINDS = ("trifrustum", "quadfrustum", "conefrustum")
# 圆台：侧面光滑，走专用构造 _solid_cfrustum_strokes。
_SOLID_CFRUSTUM_KINDS = ("conefrustum",)
_SOLID_FRUSTUM_DEFAULT_RHO = 0.5    # 未拖过第三步 → 默认截中间
_SOLID_FRUSTUM_RHO_MIN = 0.05       # ρ 余量（顶面必须严格在锥体内）


def _register_solid(kind, name, base_kind, engine):
    """注册立体图形：菜单名 + 底面画法 + 形状引擎。

    引擎签名 engine(base_pts, height, mode) -> (verts3, faces)，前 len(base_pts) 个顶点对应底面。
    """
    _SOLID_KIND_NAMES[kind] = name
    _SOLID_BASE_KIND[kind] = base_kind
    _SOLID_ENGINES[kind] = engine
    if kind not in _SOLID_KINDS:
        _SOLID_KINDS.append(kind)


def _solid_of(fig):
    """图形 id 是否立体图形：返回 (立体图形 id, 是否"被遮挡棱"那部分)；不是则 ("", False)。"""
    if fig in _SOLID_ENGINES:
        return fig, False
    if fig.endswith(_SOLID_HIDDEN_SUFFIX):
        b = fig[:-len(_SOLID_HIDDEN_SUFFIX)]
        if b in _SOLID_ENGINES:
            return b, True
    return "", False


def _solid_base_n(kind):
    """立体图形底面的顶点数（未知底面画法返回 0）。"""
    return _SOLID_BASE_VERTS.get(_SOLID_BASE_KIND.get(kind, ""), 0)


def _solid_base_needs_rect(kind):
    """底面阶段是否要画辅助矩形：矩形/圆底面不画（与轮廓重合）。"""
    return _SOLID_BASE_KIND.get(kind, "") not in ("rect", "circle")


def _solid_proj_coeff(mode="oblique"):
    """测画方式的投影系数 (u_x,u_y,u_z, v_x,v_y,v_z)（u 向右、v 向下）。

    斜二测 k=0.5·cos45°；正等测按"底面圆投影椭圆长短轴 4:√2"取 sinθ=1/3、cosθ=2√2/3。
    """
    if mode == "iso":
        c = 2.0 * math.sqrt(2.0) / 3.0        # cosθ（θ = arcsin(1/3)）
        s = 1.0 / 3.0                          # sinθ
        return (c, -c, 0.0, -s, -s, -1.0)
    k = _SOLID_K
    return (k, 1.0, 0.0, -k, 0.0, -1.0)


def _solid_proj(x, y, z, mode="oblique"):
    """3D（左手系）→ 纸面坐标 (u, v)（u 向右、v 向下）。"""
    ux, uy, uz, vx, vy, vz = _solid_proj_coeff(mode)
    x, y, z = float(x), float(y), float(z)
    return [ux * x + uy * y + uz * z, vx * x + vy * y + vz * z]


def _solid_proj3(verts3, mode="oblique"):
    return [_solid_proj(v[0], v[1], v[2], mode) for v in verts3]


def _solid_unproj(u, v, mode="oblique"):
    """纸面点 → 底面平面 (x,y,0)（解 2×2 线性方程组）。"""
    ux, uy, _uz, vx, vy, _vz = _solid_proj_coeff(mode)
    det = ux * vy - uy * vx
    if abs(det) < 1e-12:
        return [0.0, 0.0, 0.0]
    u, v = float(u), float(v)
    return [(u * vy - v * uy) / det, (v * ux - u * vx) / det, 0.0]


def _solid_plane_dir(dx, dy, mode="oblique"):
    """底面平面方向 → 纸面方向（投影线性部分）；底面等边吸附用。"""
    ux, uy, _uz, vx, vy, _vz = _solid_proj_coeff(mode)
    return (ux * dx + uy * dy, vx * dx + vy * dy)


def _solid_uz(mode="oblique"):
    """纸面 u 的线性系数；仅 _solid_cyl_sil_idx 在 off≈0 时兜底用。"""
    ux, uy, _uz, _vx, _vy, _vz = _solid_proj_coeff(mode)
    return (ux, uy)


def _solid_shift_from(cx, cy, probe, mode="oblique"):
    """纸面点 → 第二个面相对底面中心的 3D 平移 (dy, dz)（限定 yOz 平面）。"""
    _ux, uy, uz, _vx, vy, vz = _solid_proj_coeff(mode)
    du, dv = float(probe[0]) - float(cx), float(probe[1]) - float(cy)
    det = uy * vz - uz * vy
    if abs(det) < 1e-12:
        return 0.0, 0.0
    return (du * vz - dv * uz) / det, (dv * uy - du * vy) / det


def _solid_vertical_offset(probe, cx, cy, mode="oblique"):
    """鼠标到"过底面中心竖直线"的垂直距离与 dz（贴近时吸附成直柱/直锥）。"""
    _ux, _uy, uz, _vx, _vy, vz = _solid_proj_coeff(mode)
    du, dv = float(probe[0]) - float(cx), float(probe[1]) - float(cy)
    ln2 = uz * uz + vz * vz
    if ln2 < 1e-12:
        return 0.0, math.hypot(du, dv)
    t = (du * uz + dv * vz) / ln2
    return t, math.hypot(du - uz * t, dv - vz * t)


def _solid_view_dir(mode="oblique"):
    """视线方向 = 投影零空间方向（面朝前 ⇔ 外向法向·视线 < 0）。"""
    if mode == "iso":
        return (1.0, 1.0, -2.0 / 3.0)
    k = _SOLID_K
    return (1.0, -k, -k)


def _solid_proj_for(kind, requested=""):
    """本次采用的测画方式：仅圆柱/圆锥可选，其余按 FIXED / FIXED_BY_KIND。"""
    if kind in _SOLID_PROJ_CHOOSABLE and requested in _SOLID_PROJ_KINDS:
        return requested
    return _SOLID_PROJ_FIXED_BY_KIND.get(kind, _SOLID_PROJ_FIXED)


def _solid_face_front(face3, centre3, mode="oblique"):
    """面是否朝前（可见）：外向法向·视线 < 0；法向按"背离立体中心"定向。"""
    if len(face3) < 3:
        return False
    f = [(float(p[0]), float(p[1]), float(p[2])) for p in face3]
    a, b, c = f[0], f[1], f[2]
    u = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    w = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
    n = (u[1] * w[2] - u[2] * w[1],
         u[2] * w[0] - u[0] * w[2],
         u[0] * w[1] - u[1] * w[0])
    fx = sum(p[0] for p in f) / len(f)
    fy = sum(p[1] for p in f) / len(f)
    fz = sum(p[2] for p in f) / len(f)
    d = (fx - centre3[0], fy - centre3[1], fz - centre3[2])
    if n[0] * d[0] + n[1] * d[1] + n[2] * d[2] < 0.0:
        n = (-n[0], -n[1], -n[2])
    vd = _solid_view_dir(mode)
    return (n[0] * vd[0] + n[1] * vd[1] + n[2] * vd[2]) < 0.0


def _solid_chains(edges):
    """把棱集拼成尽量少的折线；优先从奇度端点出发。"""
    adj = {}
    for a, b in edges:
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)
    used = set()

    def ek(a, b):
        return (a, b) if a <= b else (b, a)

    starts = [v for v in sorted(adj) if len(adj[v]) % 2 == 1]
    starts += [v for v in sorted(adj) if len(adj[v]) % 2 == 0]
    out = []
    for v0 in starts:
        while True:
            nxt = [w for w in sorted(adj.get(v0, ())) if ek(v0, w) not in used]
            if not nxt:
                break
            chain = [v0]
            cur = v0
            while True:
                cand = None
                for w in sorted(adj.get(cur, ())):
                    if ek(cur, w) not in used:
                        cand = w
                        break
                if cand is None:
                    break
                used.add(ek(cur, cand))
                chain.append(cand)
                cur = cand
            if len(chain) >= 2:
                out.append(chain)
    return out


def _solid_strokes_from_verts(kind, verts3, faces, mode="oblique"):
    """通用绘制器后半段：投影 + 面可见性 + 棱分类 → 多笔；供引擎与台体直接调用。"""
    if not verts3 or not faces:
        return []
    p2 = _solid_proj3(verts3, mode)
    gx = sum(float(v[0]) for v in verts3) / len(verts3)
    gy = sum(float(v[1]) for v in verts3) / len(verts3)
    gz = sum(float(v[2]) for v in verts3) / len(verts3)
    front = [_solid_face_front([verts3[i] for i in fc], (gx, gy, gz), mode) for fc in faces]
    # 棱 → 相邻面（凸多面体每条棱恰好属于两个面）
    e2f = {}
    for fi, fc in enumerate(faces):
        m = len(fc)
        for t in range(m):
            a, b = int(fc[t]), int(fc[(t + 1) % m])
            key = (a, b) if a <= b else (b, a)
            e2f.setdefault(key, []).append(fi)
    sil, vis, hid = [], [], []
    for (a, b), fl in e2f.items():
        fr = [front[i] for i in fl]
        if any(fr) and not all(fr):
            sil.append((a, b))
        elif all(fr):
            vis.append((a, b))
        else:
            hid.append((a, b))
    out = []
    for chain in _solid_chains(sil) + _solid_chains(vis):
        out.append({"op": "pen", "style": _FIG_PREFIX + kind,
                    "points": [list(p2[i]) for i in chain]})
    for chain in _solid_chains(hid):
        out.append({"op": "pen", "style": _FIG_PREFIX + kind + _SOLID_HIDDEN_SUFFIX,
                    "points": [list(p2[i]) for i in chain]})
    return out


def _solid_strokes(kind, base_pts, height, mode="oblique", dy=0.0):
    """立体图形 → 笔划列表（可见棱实线 / 被遮挡棱虚线）。

    第二个面 = 底面沿 (0, dy, height) 平移；光滑侧面（圆柱/圆锥）走专用构造。
    返回 [{"style", "points"}]，颜色/粗细由调用方补。
    """
    if kind in _SOLID_CFRUSTUM_KINDS:
        # 圆台：走专用构造，默认截切比 ρ = 0.5。
        return _solid_cfrustum_strokes(kind, base_pts, float(height), mode, dy,
                                       _SOLID_FRUSTUM_DEFAULT_RHO)
    if kind in _SOLID_SMOOTH_KINDS:
        if kind in _SOLID_CONE_KINDS:
            return _solid_cone_strokes(kind, base_pts, float(height), mode, dy)
        return _solid_cyl_strokes(kind, base_pts, float(height), mode, dy)
    eng = _SOLID_ENGINES.get(kind)
    nb = _solid_base_n(kind)
    if (eng is None or nb <= 0 or len(base_pts) < nb
            or (abs(float(height)) <= 1e-9 and abs(float(dy)) <= 1e-9)):
        return []
    bp = [[float(p[0]), float(p[1])] for p in base_pts[:nb]]
    try:
        verts3, faces = eng(bp, float(height), mode, float(dy))
    except Exception:
        plugin_logger.debug("立体图形形状引擎失败", exc_info=True)
        return []
    if not verts3 or not faces:
        return []
    return _solid_strokes_from_verts(kind, verts3, faces, mode)


def _solid_rect_corner_a(x0, y0, x1, y1, mode="oblique"):
    """拖拽所定底面平面矩形的另一个角（起点→终点为该矩形的对角线）。"""
    p0 = _solid_unproj(x0, y0, mode)
    p1 = _solid_unproj(x1, y1, mode)
    e1 = _solid_proj(p1[0], p0[1], 0.0, mode)
    e2 = _solid_proj(p0[0], p1[1], 0.0, mode)
    return (float(e1[0]), float(e1[1])), (float(e2[0]), float(e2[1]))


def _solid_base_rect_guide(x0, y0, x1, y1, mode="oblique"):
    """底面阶段蓝色虚线辅助矩形（投影），按"一段 4 个数"返回。

    不能用闭合点列：QML 引导线 Canvas 按 len/4 取段数，10 个数只画一半。
    """
    e1, e2 = _solid_rect_corner_a(x0, y0, x1, y1, mode)
    x0, y0, x1, y1 = float(x0), float(y0), float(x1), float(y1)
    return [x0, y0, e1[0], e1[1],
            e1[0], e1[1], x1, y1,
            x1, y1, e2[0], e2[1],
            e2[0], e2[1], x0, y0]


def _axis_plane_strokes(ox, oy, lx, ly):
    """平面直角坐标系两轴：原点 = 起点，横/纵轴各以原点为中心、箭头朝右/朝上。"""
    ox, oy = float(ox), float(oy)
    lx, ly = abs(float(lx)), abs(float(ly))
    return [
        {"op": "pen", "style": _AXIS_ARROW_STYLE,
         "points": [[ox - lx, oy], [ox + lx, oy]]},
        {"op": "pen", "style": _AXIS_ARROW_STYLE,
         "points": [[ox, oy + ly], [ox, oy - ly]]},
    ]


def _axis_space_xy(ox, oy, x1, y1, mode="oblique"):
    """空间坐标系第一步的 xy 平面：复用四棱柱对角线拖拽；吸附正方形 ⇔ x、y 轴等长。"""
    sx, sy, snap_line = _solid_base_snap("quadprism", ox, oy, x1, y1, mode)
    return sx, sy, _solid_base_rect_guide(ox, oy, sx, sy, mode), (snap_line is not None)


def _axis_xy_pts(ox, oy, x1, y1, mode="oblique"):
    """xy 平面矩形的原点角 + 两个相邻角（原点严格为鼠标起点、不吸附）。"""
    ox, oy = float(ox), float(oy)
    e1, e2 = _solid_rect_corner_a(ox, oy, x1, y1, mode)
    return [[ox, oy], [float(e1[0]), float(e1[1])], [float(e2[0]), float(e2[1])]]


def _axis_xy_arrows(pts):
    """xy 两条轴：从原点沿两条相邻矩形边发散的两笔箭头（长度 = 矩形边长）。"""
    p0 = [float(pts[0][0]), float(pts[0][1])]
    out = []
    for p in (pts[1], pts[2]):
        out.append({"op": "pen", "style": _AXIS_ARROW_STYLE,
                    "points": [list(p0), [float(p[0]), float(p[1])]]})
    return out


def _axis_y_index(pts, mode="oblique"):
    """xy 两条轴里哪一条更接近 **y 方向**（0 = 原点→pts[1]、1 = 原点→pts[2]）——在**底面平面**里判。"""
    p0 = _solid_unproj(float(pts[0][0]), float(pts[0][1]), mode)
    best, k = None, 0
    for i, pi in enumerate((1, 2)):
        p = _solid_unproj(float(pts[pi][0]), float(pts[pi][1]), mode)
        d = (p[0] - p0[0], p[1] - p0[1])
        ln = math.hypot(d[0], d[1])
        if ln < 1e-9:
            continue
        score = abs(d[1] / ln)          # 与 +y 方向的夹角余弦绝对值（底面平面里两条边正交）
        if best is None or score > best:
            best, k = score, i
    return k


def _axis_edge_len(pts, i, mode="oblique"):
    """第 i 条 xy 轴（0 = 原点→pts[1]、1 = 原点→pts[2]）在**底面平面**里的长度 = 3D 里的轴长。"""
    pi = (1, 2)[i]
    p0 = _solid_unproj(float(pts[0][0]), float(pts[0][1]), mode)
    p = _solid_unproj(float(pts[pi][0]), float(pts[pi][1]), mode)
    return math.hypot(p[0] - p0[0], p[1] - p0[1])


def _axis_lines_cross(a0, a1, b0, b1):
    """两条直线的交点；平行/退化返回 None（坐标轴旋转/拖动后反推原点）。"""
    x1, y1 = float(a0[0]), float(a0[1])
    x2, y2 = float(a1[0]), float(a1[1])
    x3, y3 = float(b0[0]), float(b0[1])
    x4, y4 = float(b1[0]), float(b1[1])
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-9:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))


def _axis_z_stroke(ox, oy, dy):
    """z 轴那一笔：从原点竖直向上（dy < 0）或向下（dy > 0），长度 = |dy|（纸面 = 3D，1:1）。"""
    ox, oy, dy = float(ox), float(oy), float(dy)
    return {"op": "pen", "style": _AXIS_ARROW_STYLE,
            "points": [[ox, oy], [ox, oy + dy]]}


def _solid_base_snap(kind, ox, oy, x, y, mode="oblique"):
    """底面正多边形吸附：把拖拽点吸到"底面平面里是正多边形"的 4 条射线上。

    投影线性 ⇒ 两种测画法共用；未吸附时 guide=None。
    """
    dx, dy = x - ox, y - oy
    if abs(dx) < 1e-6 or abs(dy) < 1e-6:
        return x, y, None            # 贴着水平/竖直方向时不吸附，避免抽动
    asp = _figure_aspect(_SOLID_BASE_KIND.get(kind, "tri"))
    best = None
    for pdx in (1.0, -1.0):
        for pdy in (1.0, -1.0):
            wu, wv = _solid_plane_dir(pdx, pdy * asp, mode)
            ln = math.hypot(wu, wv)
            if ln < 1e-9:
                continue
            ux, uy = wu / ln, wv / ln
            t = dx * ux + dy * uy
            if t < 6.0:
                continue         # 离起点太近不吸附（否则开始拖动就跳）
            px, py = ox + ux * t, oy + uy * t
            d = math.hypot(x - px, y - py)
            if d <= _FIG_SNAP_PX and (best is None or d < best[0]):
                best = (d, px, py, ux, uy, t)
    if best is None:
        return x, y, None
    _d, px, py, ux, uy, t = best
    ext = 56.0
    return px, py, [ox, oy, ox + ux * (t + ext), oy + uy * (t + ext)]


def _solid_cyl_ring(cx, cy, x1, y1, mode="oblique"):
    """圆柱/圆锥底面（第一阶段）：起点=圆心、终点确定投影后圆的半径。"""
    c = _solid_unproj(cx, cy, mode)
    p = _solid_unproj(x1, y1, mode)
    r = math.hypot(p[0] - c[0], p[1] - c[1])
    if r <= 1e-6:
        pt = [float(cx), float(cy)]
        return [[pt[0], pt[1]] for _ in range(4)]      # 退化（刚按下）→ 同点环
    out = []
    for i in range(_CIRCLE_SEGS + 1):
        t = 2.0 * math.pi * i / _CIRCLE_SEGS
        out.append(_solid_proj(c[0] + r * math.cos(t), c[1] + r * math.sin(t), 0.0, mode))
    return out


def _solid_cyl_sil_idx(mode, off, m):
    """两条轮廓母线在底面圆环上的采样下标：解"底面椭圆切线平行于 off"的两个切点。

    不能按"投影后切线竖直"求：那只在 dy=0 时成立。
    """
    ux, uy, _uz, vx, vy, _vz = _solid_proj_coeff(mode)
    wx, wy = float(off[0]), float(off[1])
    a = vx * wx - ux * wy
    b = uy * wy - vy * wx
    if abs(a) < 1e-12 and abs(b) < 1e-12:
        # `off` 退化成 0（`dy = height = 0`，库内不会走到）→ 兜底用"切线竖直"
        _ux, _uy = _solid_uz(mode)
        t0 = math.atan2(_uy, _ux)
    else:
        t0 = math.atan2(-b, a)
    step = 2.0 * math.pi / m
    i0 = int(round(t0 / step)) % m
    return i0, (i0 + m // 2) % m


def _solid_cyl_strokes(kind, ring, height, mode="oblique", dy=0.0):
    """圆柱笔划：顶面整圈实线 + 底面按前/后分段（前实后虚）+ 两条轮廓母线。

    顶面 = z 更大的圆环；轮廓母线 = 平行于圆心连线且与两椭圆相切的线。
    可见弧 = 沿"顶面圆心 → 底面圆心"更远的那段；别用"离观察者最近"判（只在轴竖直时等价）。
    """
    if len(ring) < 4:
        return []
    h = float(height)
    dy = float(dy)
    ring = [[float(p[0]), float(p[1])] for p in ring]
    # 统一去掉闭合点（两种入参都允许）
    if len(ring) > 3 and (abs(ring[0][0] - ring[-1][0]) < 1e-9
                          and abs(ring[0][1] - ring[-1][1]) < 1e-9):
        ring = ring[:-1]
    m = len(ring)
    if m < 3:
        return []
    # 第二个面相对底面中心的纸面位移 = dy·(u_y,v_y) + h·(u_z,v_z)
    _ux2, uy2, uz2, _vx2, vy2, vz2 = _solid_proj_coeff(mode)
    off = [uy2 * dy + uz2 * h, vy2 * dy + vz2 * h]
    top = [[p[0] + off[0], p[1] + off[1]] for p in ring]
    # 轮廓母线下标 = 切线平行于 off 的两个切点（对径）
    i0, i1 = _solid_cyl_sil_idx(mode, off, m)
    arc_a = [(i0 + t) % m for t in range((i1 - i0) % m)]          # i0 → i1
    arc_b = [(i1 + t) % m for t in range((i0 - i1) % m)]          # i1 → i0
    # 顶面 = z 更大的圆环（h≥0 时是第二个面）。
    if h >= 0.0:
        lid_ring, bot_ring = top, ring
    else:
        lid_ring, bot_ring = ring, top
    # 外弧（远离顶面圆环那段）可见：取两段中点比较沿"顶面→底面"方向的投影。
    _crx = sum(p[0] for p in ring) / m                 # 底面圆环中心（纸面）
    _cry = sum(p[1] for p in ring) / m
    _sgn = -1.0 if h >= 0.0 else 1.0                   # 顶面圆心 → 底面圆心的方向 = _sgn·off
    _ox, _oy = _sgn * off[0], _sgn * off[1]
    _q = max(1, m // 4)                                # 每段长度 m/2 个采样 → 中点在下标 +m/4
    _ma, _mb = (i0 + _q) % m, (i1 + _q) % m
    _da = (ring[_ma][0] - _crx) * _ox + (ring[_ma][1] - _cry) * _oy
    _db = (ring[_mb][0] - _crx) * _ox + (ring[_mb][1] - _cry) * _oy
    front_idx, back_idx = (arc_a, arc_b) if _da > _db else (arc_b, arc_a)
    out = [{"op": "pen", "style": _FIG_PREFIX + kind,
            "points": [list(p) for p in lid_ring] + [list(lid_ring[0])]}]      # 顶面整圈

    def _arc(src, idxs):
        pts = [list(src[idxs[0]])]
        for k in idxs:
            pts.append(list(src[(k + 1) % m]))
        return pts

    out.append({"op": "pen", "style": _FIG_PREFIX + kind, "points": _arc(bot_ring, front_idx)})
    out.append({"op": "pen", "style": _FIG_PREFIX + kind + _SOLID_HIDDEN_SUFFIX,
                "points": _arc(bot_ring, back_idx)})
    for i in (i0, i1):                      # 两条轮廓母线（平行于 off、与上下两椭圆都相切）
        out.append({"op": "pen", "style": _FIG_PREFIX + kind,
                    "points": [list(ring[i]), [ring[i][0] + off[0], ring[i][1] + off[1]]]})
    return out


def _solid_cone_sil_idx(mode, ring, off, m):
    """圆锥轮廓母线在底面圆环上的下标 = 从顶点向底面椭圆作切线的切点。

    把问题搬回底面平面解（线性映射保相切），切点再取最接近的采样下标。
    """
    ux, uy, _uz, vx, vy, _vz = _solid_proj_coeff(mode)
    det = ux * vy - uy * vx
    if abs(det) < 1e-12 or m < 3:
        return None
    wx, wy = float(off[0]), float(off[1])
    px = (vy * wx - uy * wy) / det          # M⁻¹·off（顶点在底面平面上的"原像"）
    py = (ux * wy - vx * wx) / det
    d = math.hypot(px, py)
    cx = sum(float(p[0]) for p in ring) / m
    cy = sum(float(p[1]) for p in ring) / m
    c0 = _solid_unproj(cx, cy, mode)         # 底面中心（底面平面）
    p0 = _solid_unproj(ring[0][0], ring[0][1], mode)
    rad = math.hypot(p0[0] - c0[0], p0[1] - c0[1])
    if rad <= 1e-9 or d <= rad * (1.0 + 1e-9):
        return None                          # 切线不存在（顶点在底面椭圆内部）
    alpha = math.acos(max(-1.0, min(1.0, rad / d)))
    th = math.atan2(py, px)
    step = 2.0 * math.pi / m
    i0 = int(round((th - alpha) / step)) % m
    i1 = int(round((th + alpha) / step)) % m
    if i0 == i1:
        return None                          # α 太小 → 两个切点落回同一个采样点（退化成一点）
    return i0, i1


def _solid_cone_strokes(kind, ring, height, mode="oblique", dy=0.0):
    """圆锥笔划：底面圆环按可见性分段 + 两条轮廓母线（顶点 → 切点）。

    顶点在底面上方且切线存在 → 背离顶点那段可见；顶点在下方/共面 → 整圈实线。
    """
    if len(ring) < 4:
        return []
    h = float(height)
    dy = float(dy)
    ring = [[float(p[0]), float(p[1])] for p in ring]
    # 统一去掉闭合点（两种入参都允许）
    if len(ring) > 3 and (abs(ring[0][0] - ring[-1][0]) < 1e-9
                          and abs(ring[0][1] - ring[-1][1]) < 1e-9):
        ring = ring[:-1]
    m = len(ring)
    if m < 3:
        return []
    _ux, uy, uz, _vx, vy, vz = _solid_proj_coeff(mode)
    off = [uy * dy + uz * h, vy * dy + vz * h]        # 顶点相对底面中心的纸面位移
    cx = sum(p[0] for p in ring) / m
    cy = sum(p[1] for p in ring) / m
    apex = [cx + off[0], cy + off[1]]
    closed = [list(p) for p in ring] + [list(ring[0])]
    sil = _solid_cone_sil_idx(mode, ring, off, m)
    if sil is None:
        # 顶点在底面椭圆内部 → 轮廓就是底面椭圆
        return [{"op": "pen", "style": _FIG_PREFIX + kind, "points": closed}]
    i0, i1 = sil
    arc_a = [(i0 + t) % m for t in range((i1 - i0) % m)]          # i0 → i1
    arc_b = [(i1 + t) % m for t in range((i0 - i1) % m)]          # i1 → i0

    def _arc(idxs):
        pts = [list(ring[idxs[0]])]
        for k in idxs:
            pts.append(list(ring[(k + 1) % m]))
        return pts

    out = []
    if h > 0.0:
        # 可见弧 = 背离顶点的那段（中点沿 −off 更远）
        _q = max(1, m // 4)
        _ma, _mb = (i0 + _q) % m, (i1 + _q) % m
        _da = -((ring[_ma][0] - cx) * off[0] + (ring[_ma][1] - cy) * off[1])
        _db = -((ring[_mb][0] - cx) * off[0] + (ring[_mb][1] - cy) * off[1])
        front_idx, back_idx = (arc_a, arc_b) if _da > _db else (arc_b, arc_a)
        out.append({"op": "pen", "style": _FIG_PREFIX + kind, "points": _arc(front_idx)})
        out.append({"op": "pen", "style": _FIG_PREFIX + kind + _SOLID_HIDDEN_SUFFIX,
                    "points": _arc(back_idx)})
    else:
        # 顶点在底面平面下方/共面 → 底面全部可见 → 整圈实线
        out.append({"op": "pen", "style": _FIG_PREFIX + kind, "points": closed})
    for i in (i0, i1):      # 两条轮廓母线：顶点 → 底面椭圆上的切点
        out.append({"op": "pen", "style": _FIG_PREFIX + kind,
                    "points": [list(ring[i]), list(apex)]})
    return out


def _solid_sphere_strokes(kind, cx, cy, r, mode="iso"):
    """球笔划：轮廓圆 + 两个半径圆投影椭圆（各分可见/被遮挡），共 5 笔。

    一步成型：起点=球心、拖拽长度=投影半径；椭圆长短轴比 = 该测画法下水平大圆投影比。
    """
    cx, cy = float(cx), float(cy)
    r = max(0.0, float(r))
    ux, uy, _uz, vx, vy, _vz = _solid_proj_coeff(mode)
    awx = math.hypot(ux, uy)          # 单位"水平大圆"投影椭圆的半宽
    awy = math.hypot(vx, vy)          # ……的半高（正等测 = 4/3 与 √2/3 → 比值 4:√2）
    kk = (awy / awx) if awx > 1e-9 else 1.0      # 短半轴 / 长半轴
    n = _CIRCLE_SEGS
    out = []
    # ① 轮廓圆（实线、闭合）
    ring = [[cx + r * math.cos(2.0 * math.pi * i / n),
             cy + r * math.sin(2.0 * math.pi * i / n)] for i in range(n)]
    out.append({"op": "pen", "style": _FIG_PREFIX + kind, "points": ring + [list(ring[0])]})

    def _half(ax, ay, t0, t1, solid):
        """投影椭圆的半圈。"""
        m = max(2, n // 2)
        pts = [[cx + ax * math.cos(t0 + (t1 - t0) * i / m),
                cy + ay * math.sin(t0 + (t1 - t0) * i / m)] for i in range(m + 1)]
        return {"op": "pen",
                "style": _FIG_PREFIX + kind + ("" if solid else _SOLID_HIDDEN_SUFFIX),
                "points": pts}

    # ② 赤道（与 xOy 平行）：半轴 (r, r·kk)；v 向下 → sin t > 0 是下半圈
    out.append(_half(r, r * kk, 0.0, math.pi, True))              # 下半（实线）
    out.append(_half(r, r * kk, math.pi, 2.0 * math.pi, False))   # 上半（虚线）
    # ③ 长轴竖直的大圆：半轴 (r·kk, r)；cos t < 0 是左半圈
    out.append(_half(r * kk, r, 0.5 * math.pi, 1.5 * math.pi, True))     # 左半（实线）
    out.append(_half(r * kk, r, -0.5 * math.pi, 0.5 * math.pi, False))   # 右半（虚线）
    return out


def _solid_base_outline(kind, x0, y0, x1, y1, mode="oblique"):
    """底面（第一阶段）轮廓 = 底面图形在底面平面里构造后逐点投影。

    鼠标终点相邻的 y 边是底边、顶点在对边中点；两种测画法共用。
    """
    bs = _SOLID_BASE_KIND.get(kind, "tri")
    x0, y0, x1, y1 = float(x0), float(y0), float(x1), float(y1)
    if bs == "circle":
        # 圆柱/圆锥：起点 = 圆心、终点在投影后的圆上
        return _solid_cyl_ring(x0, y0, x1, y1, mode)
    if abs(y1 - y0) <= 1e-6:
        # 退化成水平线（刚按下）→ 同点退化三角形，避免空点列
        return [[x0, y0], [x1, y1], [x1, y1], [x0, y0]]
    p0 = _solid_unproj(x0, y0, mode)
    p1 = _solid_unproj(x1, y1, mode)
    # 角色分配：让鼠标终点一侧成为辅助矩形的下边（顶点在其对边中点）。
    s = 1.0 if p1[0] >= p0[0] else -1.0
    plane = _figure_points(bs, p0[1], s * p0[0], p1[1], s * p1[0])
    if not plane:
        return []
    out = []
    for p in plane:
        xp = s * float(p[1])                     # 还原符号
        yp = float(p[0])
        out.append(_solid_proj(xp, yp, 0.0, mode))
    return out


def _solid_base_pts(kind, x0, y0, x1, y1, mode="oblique"):
    """底面轮廓的**顶点**（去掉闭合点）。"""
    loop = _solid_base_outline(kind, x0, y0, x1, y1, mode)
    return [list(p) for p in loop[:-1]] if len(loop) > 1 else []


def _solid_base_centre(bpts):
    """底面顶点在纸面上的中心（= 顶点平均；仿射投影保重心）。"""
    if not bpts:
        return (0.0, 0.0)
    return (sum(float(p[0]) for p in bpts) / len(bpts),
            sum(float(p[1]) for p in bpts) / len(bpts))


def _solid_second_centre(bpts, dy, dz, mode="oblique"):
    """第二个面（顶面/底面）中心在**纸面上**的位置 = 底面中心 + (0, dy, dz) 的投影位移。"""
    cx, cy = _solid_base_centre(bpts)
    _ux, uy, uz, _vx, vy, vz = _solid_proj_coeff(mode)
    return (cx + uy * float(dy) + uz * float(dz),
            cy + vy * float(dy) + vz * float(dz))


def _solid_default_h(bpts, mode="oblique"):
    """默认升维高度：底面平面里的平均半径 × _SOLID_DEFAULT_H_K。

    必须在底面平面里量（纸面量偏小且随测画法变化）。
    """
    if not bpts:
        return 0.0
    p3 = [_solid_unproj(p[0], p[1], mode) for p in bpts]
    cx = sum(v[0] for v in p3) / len(p3)
    cy = sum(v[1] for v in p3) / len(p3)
    r = sum(math.hypot(v[0] - cx, v[1] - cy) for v in p3) / len(p3)
    return max(_SOLID_MIN_H, r * _SOLID_DEFAULT_H_K)


# ---------- 形状引擎：正柱体 / 锥体 / 台体 ----------
def _solid_engine_prism(base_pts, height, mode="oblique", dy=0.0):
    """柱体引擎：底面沿 (0, dy, height) 平移出第二个面；面表 = 底面 + 顶面 + 侧面。"""
    n = len(base_pts)
    if n < 3:
        return [], []
    bottom = [_solid_unproj(p[0], p[1], mode) for p in base_pts]
    top = [[v[0], v[1] + float(dy), float(height)] for v in bottom]
    verts3 = bottom + top
    faces = [list(range(n)), [n + i for i in range(n)]]
    for i in range(n):
        j = (i + 1) % n
        faces.append([i, j, n + j, n + i])
    return verts3, faces


def _solid_engine_none(base_pts, height, mode="oblique", dy=0.0):
    """占位引擎（球）：返回空表，通用绘制器自然不画。"""
    return [], []


def _solid_engine_pyramid(base_pts, height, mode="oblique", dy=0.0):
    """锥体引擎：第二个面收成一个顶点（底面中心 + (0, dy, height)）。"""
    n = len(base_pts)
    if n < 3:
        return [], []
    bottom = [_solid_unproj(p[0], p[1], mode) for p in base_pts]
    cxs = sum(v[0] for v in bottom) / n
    cys = sum(v[1] for v in bottom) / n
    verts3 = bottom + [[cxs, cys + float(dy), float(height)]]
    apex_i = n
    faces = [list(range(n))]
    for i in range(n):
        faces.append([i, (i + 1) % n, apex_i])
    return verts3, faces


_register_solid("triprism", "三棱柱", "tri", _solid_engine_prism)
_register_solid("quadprism", "四棱柱", "rect", _solid_engine_prism)
# 圆柱实际走 _solid_cyl_strokes，这里的引擎只用于注册表完整性。
_register_solid("cylinder", "圆柱", "circle", _solid_engine_prism)
# 三棱锥：直三棱锥有正四面体吸附（底面正三角形时）。
_register_solid("tripyramid", "三棱锥", "tri", _solid_engine_pyramid)
def _solid_engine_frustum(base_pts, height, mode="oblique", dy=0.0, rho=None):
    """台体（三棱台）引擎：顶面 = 顶点 + ρ·(底面 − 顶点)，ρ=1 为底面、ρ=0 为顶点。"""
    n = len(base_pts)
    if n < 3:
        return [], []
    if rho is None:
        rho = _SOLID_FRUSTUM_DEFAULT_RHO
    rho = max(0.0, min(1.0, float(rho)))
    bottom = [_solid_unproj(p[0], p[1], mode) for p in base_pts]
    cxs = sum(v[0] for v in bottom) / n
    cys = sum(v[1] for v in bottom) / n
    apex = [cxs, cys + float(dy), float(height)]
    top = [[apex[0] + rho * (v[0] - apex[0]),
            apex[1] + rho * (v[1] - apex[1]),
            apex[2] + rho * (v[2] - apex[2])] for v in bottom]
    verts3 = bottom + top
    faces = [list(range(n)), [n + i for i in range(n)]]
    for i in range(n):
        j = (i + 1) % n
        faces.append([i, j, n + j, n + i])
    return verts3, faces


def _solid_cfrustum_strokes(kind, ring, height, mode="oblique", dy=0.0,
                            rho=_SOLID_FRUSTUM_DEFAULT_RHO):
    """圆台笔划：上下两椭圆（上面整圈实线，下面按前/后分段）+ 两条轮廓母线。

    轮廓母线同虚顶点圆锥的切线（_solid_cone_sil_idx）；rho = 截切比。
    """
    if len(ring) < 4:
        return []
    h = float(height)
    dy = float(dy)
    rho = max(0.0, min(1.0, float(rho)))
    ring = [[float(p[0]), float(p[1])] for p in ring]
    # 统一去掉闭合点（两种入参都允许）
    if len(ring) > 3 and (abs(ring[0][0] - ring[-1][0]) < 1e-9
                          and abs(ring[0][1] - ring[-1][1]) < 1e-9):
        ring = ring[:-1]
    m = len(ring)
    if m < 3:
        return []
    _ux, uy, uz, _vx, vy, vz = _solid_proj_coeff(mode)
    off = [uy * dy + uz * h, vy * dy + vz * h]        # 虚顶点相对底面中心的纸面位移
    cx = sum(p[0] for p in ring) / m
    cy = sum(p[1] for p in ring) / m
    apex = [cx + off[0], cy + off[1]]
    # 截口（顶面）圆环：每点 = 顶点 + ρ·(底面点 − 顶点)（仿射 → 纸面同样处理）
    cut = [[apex[0] + rho * (p[0] - apex[0]), apex[1] + rho * (p[1] - apex[1])] for p in ring]
    sil = _solid_cone_sil_idx(mode, ring, off, m)
    if sil is None:
        # 切线不存在 → 轮廓就是底面椭圆，截口在其内部（被挡住）
        return [{"op": "pen", "style": _FIG_PREFIX + kind,
                 "points": [list(p) for p in ring] + [list(ring[0])]},
                {"op": "pen", "style": _FIG_PREFIX + kind + _SOLID_HIDDEN_SUFFIX,
                 "points": [list(p) for p in cut] + [list(cut[0])]}]
    i0, i1 = sil
    arc_a = [(i0 + t) % m for t in range((i1 - i0) % m)]          # i0 → i1
    arc_b = [(i1 + t) % m for t in range((i0 - i1) % m)]          # i1 → i0
    # 上面那个椭圆 = 整圈露出；截口中心 = 底面中心 + off·(1−ρ)。
    c_cut = (cx + off[0] * (1.0 - rho), cy + off[1] * (1.0 - rho))
    if h > 0.0:
        lid, lid_c, bot, bot_c = cut, c_cut, ring, (cx, cy)
    else:
        lid, lid_c, bot, bot_c = ring, (cx, cy), cut, c_cut
    # 外弧 = 沿"上面椭圆中心 → 下面椭圆中心"更远的那段（与圆柱同判据）
    _ox, _oy = bot_c[0] - lid_c[0], bot_c[1] - lid_c[1]
    _q = max(1, m // 4)
    _ma, _mb = (i0 + _q) % m, (i1 + _q) % m
    _da = (ring[_ma][0] - cx) * _ox + (ring[_ma][1] - cy) * _oy
    _db = (ring[_mb][0] - cx) * _ox + (ring[_mb][1] - cy) * _oy
    front_idx, back_idx = (arc_a, arc_b) if _da > _db else (arc_b, arc_a)

    def _arc(src, idxs):
        pts = [list(src[idxs[0]])]
        for k in idxs:
            pts.append(list(src[(k + 1) % m]))
        return pts

    out = [{"op": "pen", "style": _FIG_PREFIX + kind,
            "points": [list(p) for p in lid] + [list(lid[0])]}]                 # 上面整圈
    out.append({"op": "pen", "style": _FIG_PREFIX + kind, "points": _arc(bot, front_idx)})
    out.append({"op": "pen", "style": _FIG_PREFIX + kind + _SOLID_HIDDEN_SUFFIX,
                "points": _arc(bot, back_idx)})
    for i in (i0, i1):                      # 轮廓母线：底面切点 → 截口对应点
        out.append({"op": "pen", "style": _FIG_PREFIX + kind,
                    "points": [list(ring[i]), list(cut[i])]})
    return out


def _solid_frustum_strokes(kind, base_pts, height, mode="oblique", dy=0.0,
                           rho=_SOLID_FRUSTUM_DEFAULT_RHO):
    """台体笔划：圆台走光滑侧面专用构造；多边形台体自己建 verts3/faces 后走通用绘制器。"""
    if kind in _SOLID_CFRUSTUM_KINDS:
        return _solid_cfrustum_strokes(kind, base_pts, height, mode, dy, rho)
    nb = _solid_base_n(kind)
    if nb <= 0 or len(base_pts) < nb:
        return []
    bp = [[float(p[0]), float(p[1])] for p in base_pts[:nb]]
    try:
        verts3, faces = _solid_engine_frustum(bp, float(height), mode, float(dy), float(rho))
    except Exception:
        plugin_logger.debug("台体形状引擎失败", exc_info=True)
        return []
    return _solid_strokes_from_verts(kind, verts3, faces, mode)


# 四棱锥：直四棱锥不做正六面体吸附（仍提示"直四棱锥"）。
_register_solid("quadpyramid", "四棱锥", "rect", _solid_engine_pyramid)
# 圆锥：走 _solid_cone_strokes；升维为顶点，同样有"直圆锥"吸附。
_register_solid("cone", "圆锥", "circle", _solid_engine_pyramid)
# 三棱台：多一步截顶面，走 _solid_frustum_strokes（带截切比 ρ）。
_register_solid("trifrustum", "三棱台", "tri", _solid_engine_frustum)
# 四棱台/圆台：同样三步；圆台侧面光滑，转 _solid_cfrustum_strokes。
_register_solid("quadfrustum", "四棱台", "rect", _solid_engine_frustum)
_register_solid("conefrustum", "圆台", "circle", _solid_engine_frustum)
# 球：一步成型、走专用构造；引擎不会被调用，只为注册表完整。
_register_solid("sphere", "球", "", _solid_engine_none)


def _figure_snap(kind, ox, oy, x, y):
    """等边吸附：把点吸到过起点、使辅助矩形长宽比 = _figure_aspect(kind) 的对角线方向。

    返回 (px, py, guide)；未吸附时 guide=None。
    """
    dx, dy = x - ox, y - oy
    if abs(dx) < 1e-6 or abs(dy) < 1e-6:
        return x, y, None            # 贴着水平/竖直方向时不吸附，避免抽动
    ratio = _figure_aspect(kind)
    vx = ratio if dx > 0 else -ratio     # 保证方向与鼠标同象限
    vy = 1.0 if dy > 0 else -1.0
    ln = math.hypot(vx, vy)
    ux, uy = vx / ln, vy / ln
    t = dx * ux + dy * uy            # 投影长度（同象限 ⇒ 恒 >= 0）
    if t < 6.0:
        return x, y, None            # 离起点太近不吸附（否则开始拖动就跳）
    px, py = ox + ux * t, oy + uy * t
    if math.hypot(x - px, y - py) > _FIG_SNAP_PX:
        return x, y, None
    ext = 56.0                       # 引导线在吸附点后再延伸一段（"适当长度"）
    return px, py, [ox, oy, ox + ux * (t + ext), oy + uy * (t + ext)]


def _sector_rot(ux, uy, deg):
    """把单位向量按 deg 旋转（屏幕坐标 y 向下 → 正角度在视觉上是**顺时针**）。"""
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    return ux * ca - uy * sa, ux * sa + uy * ca


def _sector_angle(u1x, u1y, u2x, u2y):
    """从 u1 到 u2 的带符号夹角（度，正 = 屏幕顺时针）。"""
    cross = u1x * u2y - u1y * u2x
    dot = u1x * u2x + u1y * u2y
    return math.degrees(math.atan2(cross, dot))


def _sector_figure_points(cx, cy, rx, ry, sweep_deg):
    """扇形存盘点列 = [圆心] + 闭合轮廓；弧从半径1扫过 sweep_deg（正 = 顺时针）。"""
    cx, cy = float(cx), float(cy)
    rr = math.hypot(float(rx), float(ry))
    if rr <= 1e-9:
        return [[cx, cy]]
    ux, uy = float(rx) / rr, float(ry) / rr
    n = max(2, int(abs(sweep_deg) / 360.0 * _CIRCLE_SEGS) + 1)
    loop = [[cx + float(rx), cy + float(ry)]]
    for i in range(1, n + 1):
        vx, vy = _sector_rot(ux, uy, sweep_deg * i / float(n))
        loop.append([cx + vx * rr, cy + vy * rr])
    loop.append([cx, cy])                     # 回圆心
    loop.append(list(loop[0]))                # 回半径1端点并闭合
    return [[cx, cy]] + loop


def _guide_circle(cx, cy, rr, segs=48):
    """整圆的蓝色虚线引导线（扁平分段 [x0,y0,x1,y1, ...]，供 QML 引导线 Canvas 画）。"""
    out = []
    for i in range(segs):
        a0 = 2.0 * math.pi * i / segs
        a1 = 2.0 * math.pi * (i + 1) / segs
        out += [cx + rr * math.cos(a0), cy + rr * math.sin(a0),
                cx + rr * math.cos(a1), cy + rr * math.sin(a1)]
    return out


def _pf_nearest_end_idx(pts, x, y):
    """多边形随心画：任意位置按下时从链的哪一端接着画（同距取靠右、再取靠下）。"""
    if not pts:
        return 0
    a, b = pts[0], pts[-1]
    da = math.hypot(float(x) - float(a[0]), float(y) - float(a[1]))
    db = math.hypot(float(x) - float(b[0]), float(y) - float(b[1]))
    if abs(da - db) > 1e-9:
        return 0 if da < db else len(pts) - 1
    if abs(float(a[0]) - float(b[0])) > 1e-9:
        return 0 if float(a[0]) > float(b[0]) else len(pts) - 1
    return 0 if float(a[1]) > float(b[1]) else len(pts) - 1


def _pf_edge_snap(prev, start, mx, my):
    """下一条边：按内角 30°/45° 倍数吸附，保持旋转侧与边长；返回 (端点, 内角)。"""
    dvx, dvy = prev[0] - start[0], prev[1] - start[1]     # 顶点 → 上一顶点（上一条边的反向）
    dl = math.hypot(dvx, dvy)
    mvx, mvy = float(mx) - start[0], float(my) - start[1]
    ml = math.hypot(mvx, mvy)
    if dl <= 1e-9 or ml <= 1e-9:
        return [float(mx), float(my)], 0.0
    ux, uy = mvx / ml, mvy / ml
    sa = _sector_angle(dvx / dl, dvy / dl, ux, uy)          # (-180, 180]
    ang = abs(sa)
    thr = min(15.0, math.degrees(math.asin(min(1.0, _FIG_SNAP_PX / max(ml, 1e-6)))))
    best = None
    for c in _PF_ANGLE_DEGS:
        d2 = abs(ang - c)
        if d2 <= thr and (best is None or d2 < best[0]):
            best = (d2, c)
    if best is None:
        return [float(mx), float(my)], ang
    sgn = 1.0 if sa >= 0.0 else -1.0                        # 正好 0° 算顺时针侧
    nx, ny = _sector_rot(dvx / dl, dvy / dl, sgn * best[1])
    return [start[0] + nx * ml, start[1] + ny * ml], best[1]


def _pf_bisect_pt(prev, start, end, dist=_PF_HINT_R):
    """内角平分线上、距顶点 dist 的一点（角度提示胶囊锚点）。

    "屏幕 28px 恒定"需要调用方传 _PF_HINT_R / viewScale。
    """
    v1x, v1y = float(prev[0]) - float(start[0]), float(prev[1]) - float(start[1])
    v2x, v2y = float(end[0]) - float(start[0]), float(end[1]) - float(start[1])
    l1, l2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
    if l1 <= 1e-9 or l2 <= 1e-9:
        return [float(start[0]), float(start[1])]
    bx, by = v1x / l1 + v2x / l2, v1y / l1 + v2y / l2
    bl = math.hypot(bx, by)
    if bl <= 1e-6:
        # 两边几乎反向（≈180°）→ 平分线退化，改用新边法向
        bx, by = -v2y / l2, v2x / l2
        bl = 1.0
    dist = float(dist)
    return [float(start[0]) + bx / bl * dist,
            float(start[1]) + by / bl * dist]


def _pf_interior_angle(prev, start, end):
    """顶点 start 处、两边（start→prev 与 start→end）的**内角**（度，0~180）。"""
    v1x, v1y = float(prev[0]) - float(start[0]), float(prev[1]) - float(start[1])
    v2x, v2y = float(end[0]) - float(start[0]), float(end[1]) - float(start[1])
    l1, l2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
    if l1 <= 1e-9 or l2 <= 1e-9:
        return 0.0
    return abs(_sector_angle(v1x / l1, v1y / l1, v2x / l2, v2y / l2))


def _pf_ref_edges(pts):
    """多边形随心画的"已有的边"：链上相邻顶点 → [(下标 i, 单位方向 (ux,uy), 长度), ...]。"""
    out = []
    for i in range(len(pts) - 1):
        ax, ay = float(pts[i][0]), float(pts[i][1])
        bx, by = float(pts[i + 1][0]), float(pts[i + 1][1])
        ln = math.hypot(bx - ax, by - ay)
        if ln > 1e-9:
            out.append((i, (bx - ax) / ln, (by - ay) / ln, ln))
    return out


def _pf_match_para(refs, ux, uy, ln, skip=()):
    """在已有边里找与方向平行的边（偏差最小）；skip = 相邻边下标。"""
    thr = min(15.0, math.degrees(math.asin(min(1.0, _FIG_SNAP_PX / max(ln, 1e-6)))))
    best = None
    for (i, ex, ey, _el) in refs:
        if i in skip:
            continue
        sd = _sector_angle(ux, uy, ex, ey)
        dev = min(abs(sd), 180.0 - abs(sd))
        if dev <= thr and (best is None or dev < best[0]):
            best = (dev, i, ex, ey)
    return best


def _pf_match_eq(refs, ln):
    """在已有边里找等长边（差 ≤ _FIG_SNAP_PX）。"""
    best = None
    for (i, _ex, _ey, el) in refs:
        d = abs(ln - el)
        if d <= _FIG_SNAP_PX and (best is None or d < best[0]):
            best = (d, i, el)
    return best


def _pf_para_dir(ex, ey, ux, uy):
    """取与参考方向 (ux,uy) 同侧的那一支平行方向（±ex,±ey）。"""
    sd = _sector_angle(ux, uy, ex, ey)
    return (ex, ey) if abs(sd) <= 90.0 else (-ex, -ey)


def _pf_ray_hit_line(start, ux, uy, px, py, dx, dy):
    """射线 start + t*(ux,uy)（t ≥ 0）与过 (px,py)、方向 (dx,dy) 的直线的交点；平行/反向时 None。"""
    den = ux * dy - uy * dx
    if abs(den) < 1e-9:
        return None
    t = ((px - float(start[0])) * dy - (py - float(start[1])) * dx) / den
    if t < 0.0:
        return None
    return [float(start[0]) + ux * t, float(start[1]) + uy * t]


def _pf_gap_near_mouse(end, m):
    """位移保护：终点离鼠标 > _PF_GAP_SNAP_MAX 就丢弃（近平行直线交点会飞到极远）。"""
    return (math.hypot(float(end[0]) - float(m[0]), float(end[1]) - float(m[1]))
            <= _PF_GAP_SNAP_MAX)


def _pf_ray_hit_circle(start, ux, uy, cx, cy, rr, t_hint):
    """射线 start + t*(ux,uy)（t ≥ 0）与以 (cx,cy) 为心、半径 rr 的圆的交点（取离 t_hint 最近的解）。"""
    wx, wy = float(start[0]) - float(cx), float(start[1]) - float(cy)
    b = 2.0 * (wx * ux + wy * uy)
    c = wx * wx + wy * wy - rr * rr
    disc = b * b - 4.0 * c
    if disc < 0.0:
        return None
    sq = math.sqrt(disc)
    cands = [t for t in ((-b + sq) / 2.0, (-b - sq) / 2.0) if t >= 0.0]
    if not cands:
        return None
    t = min(cands, key=lambda v: abs(v - t_hint))
    return [float(start[0]) + ux * t, float(start[1]) + uy * t]


def _pf_snap_solution(pts, m, ang_end):
    """等长/平行吸附的最终解（等长与角度吸附可共存）。

    优先级：闭合 > 平行 > 等长/角度；平行只改方向、等长只改长度。
    ⚠️ 不做"与相邻边平行"（两线会重合）；返回 (端点, 平行参照边, 等长参照边, 是否缺口连线)。
    """
    if not pts or len(pts) < 2:
        return None
    start = pts[-1]
    far = pts[0]
    refs = _pf_ref_edges(pts)
    if not refs:
        return None
    ux = float(ang_end[0]) - float(start[0])
    uy = float(ang_end[1]) - float(start[1])
    ln_ang = math.hypot(ux, uy)
    if ln_ang <= 1e-9:
        return None
    ux, uy = ux / ln_ang, uy / ln_ang          # 角度吸附后的单位方向
    vx = float(m[0]) - float(start[0])
    vy = float(m[1]) - float(start[1])
    ln_raw = math.hypot(vx, vy)
    if ln_raw <= 1e-9:
        return None
    rux, ruy = vx / ln_raw, vy / ln_raw        # 鼠标原始方向（平行判定用它，不受角度吸附干扰）
    # ① 正在画的那条边（跳过相邻边）
    par = _pf_match_para(refs, rux, ruy, ln_raw, (refs[-1][0],))
    eq = _pf_match_eq(refs, ln_raw)
    if par is not None or eq is not None:
        px, py = ux, uy
        if par is not None:
            px, py = _pf_para_dir(par[2], par[3], rux, ruy)   # 平行：方向吸到严格平行
        ln_new = eq[2] if eq is not None else ln_raw          # 等长：长度吸到相等（可与角度共存）
        return ([float(start[0]) + px * ln_new, float(start[1]) + py * ln_new],
                None if par is None else par[1],
                None if eq is None else eq[1], False)
    # ② 缺口连线（far → 鼠标）：方向仍用角度吸附后的 u
    gvx = float(m[0]) - float(far[0])
    gvy = float(m[1]) - float(far[1])
    gln = math.hypot(gvx, gvy)
    if gln > 1e-9:
        # 缺口连线与 far 处第一条边共用端点 → 同样跳过
        gpar = _pf_match_para(refs, gvx / gln, gvy / gln, gln, (refs[0][0],))
        if gpar is not None:
            end = _pf_ray_hit_line(start, ux, uy, far[0], far[1],
                                   gpar[2], gpar[3])
            # 近共线交点在极远 → 丢弃（终点停在鼠标处）
            if end is not None and _pf_gap_near_mouse(end, m):
                return (end, gpar[1], None, True)
        geq = _pf_match_eq(refs, gln)
        if geq is not None:
            end = _pf_ray_hit_circle(start, ux, uy, far[0], far[1], geq[2], ln_raw)
            if end is not None and _pf_gap_near_mouse(end, m):
                return (end, None, geq[1], True)
    return None


def _pf_highlight_segs(pts, sol):
    """等长/平行命中的两边 → 蓝色描边段；缺口连线改由 QML 引导线层画。"""
    end, ip, ie, is_gap = sol[0], sol[1], sol[2], sol[3]
    out = []
    for idx in (ip, ie):
        if idx is None:
            continue
        a, b = pts[idx], pts[idx + 1]
        out += [float(a[0]), float(a[1]), float(b[0]), float(b[1])]
    if not is_gap:
        anchor = pts[-1]
        out += [float(anchor[0]), float(anchor[1]), float(end[0]), float(end[1])]
    return out


def _figure_ray_snap(ox, oy, x, y):
    """直角三角特殊角射线吸附（30°/45°/60°）；未吸附返回 snap_id=""。"""
    dx, dy = float(x) - float(ox), float(y) - float(oy)
    if math.hypot(dx, dy) < 6.0:
        return x, y, None, ""       # 离起点太近不吸附（否则刚开始拖动就跳）
    sx = 1.0 if dx >= 0.0 else -1.0
    sy = 1.0 if dy >= 0.0 else -1.0
    best = None                      # (垂直距离, 投影长, ux, uy, snap_id)
    for deg, sid in _RTRI_RAYS:
        a = math.radians(deg)
        ux, uy = math.cos(a) * sx, math.sin(a) * sy
        t = dx * ux + dy * uy        # 投影长度（同象限 ⇒ >= 0）
        if t <= 0.0:
            continue
        perp = math.hypot(x - (ox + ux * t), y - (oy + uy * t))
        if best is None or perp < best[0]:
            best = (perp, t, ux, uy, sid)
    if best is None or best[0] > _FIG_SNAP_PX:
        return x, y, None, ""
    _, t, ux, uy, sid = best
    ext = 56.0
    px, py = ox + ux * t, oy + uy * t
    return px, py, [ox, oy, ox + ux * (t + ext), oy + uy * (t + ext)], sid


def _polyline_dense_track(points, max_gap=None):
    """形状线/图形按直线段密集化（不走 CR）；knots 语义同 _stroke_dense_track。"""
    pts, idx = _dedupe_indexed(points)
    if not pts:
        return [], []
    if _is_degenerate(pts):
        return [[pts[0][0], pts[0][1]]], [idx[0]]
    gap = float(max_gap) if max_gap else 4.0
    gap = max(1.0, gap)
    dense = [[pts[0][0], pts[0][1]]]
    knots = [idx[0]]
    for i in range(len(pts) - 1):
        ax, ay = pts[i][0], pts[i][1]
        bx, by = pts[i + 1][0], pts[i + 1][1]
        seg = math.hypot(bx - ax, by - ay)
        n = max(1, int(math.ceil(seg / gap)))
        for k in range(1, n + 1):
            tt = k / float(n)
            dense.append([ax + (bx - ax) * tt, ay + (by - ay) * tt])
            knots.append(idx[i + 1] if k == n else -1)
    return dense, knots


def _arrow_geometry(w):
    """箭头（V 形）的臂长与半角（rad）。绘制与 _shape_extent 共用，避免两处漂移。"""
    return max(6.0, w * 2.5), math.radians(30.0)


def _ray_step(w):
    """光线上相邻箭头的目标间距（越粗间距越大）。"""
    return max(160.0, w * 48.0)


def _hatch_geometry(w):
    """剖面线杭齿的长度与间距。"""
    return max(4.0, w * 2.0), max(5.0, w * 2.5)


def _draw_arrow_head(painter, pen, tx, ty, ux, uy, hl, half):
    """在 (tx,ty) 画指向 (ux,uy) 的 V 形箭头，臂长 hl、半角 half。"""
    nx, ny = -uy, ux
    bl = math.cos(half) * hl
    sl = math.sin(half) * hl
    painter.setPen(pen)
    for s in (1.0, -1.0):
        painter.drawLine(QPointF(tx, ty),
                         QPointF(tx - ux * bl + nx * sl * s,
                                 ty - uy * bl + ny * sl * s))


def _line_style_of(stroke):
    """取"形状线"的线型 id；手写笔/旧数据返回 ""（渲染与手写笔一致）。"""
    st = stroke.get("style") or ""
    return st if st in _LINE_SHAPES else ""


def _shape_extent(stroke):
    """形状线超出中心线的视觉半宽（px）；图层外扩/选择框/圈选/命中都必须用它。"""
    style = _line_style_of(stroke)
    w = float(stroke.get("width", 4.0))
    if _figure_of(stroke):
        return w * 0.5                            # 图形：墨迹就是轮廓，不外扩
    if not style:
        return 0.0
    if style in ("arrow", "dblarrow", "ray"):
        hl, half = _arrow_geometry(w)
        return math.sin(half) * hl + w * 0.5    # 箭头臂的法向分量 + 线半宽
    if style == "hatch":
        tl, _gap = _hatch_geometry(w)
        return math.sqrt(0.5) * tl + w * 0.5    # 梳齿 45° → 法向分量 = tl/√2
    if style == "wave":
        return w * 0.5 + w * 0.5                 # 正弦振幅 + 线半宽
    if style == "double":
        return max(1.2, w * 0.5) + max(1.0, w * 0.45) / 2.0   # 法向偏移 + 单线半宽
    return w * 0.5                               # 虚线/点虚线/点状虚线


def _pattern_axis(stroke, pts):
    """图案基准轴 → (x0,y0,x1,y1,off,rlen)；pat = 擦除前原线两端，图案按原线参数化。"""
    p0, p1 = pts[0], pts[-1]
    ref = stroke.get("pat")
    if ref and len(ref) >= 4:
        x0, y0, x1, y1 = float(ref[0]), float(ref[1]), float(ref[2]), float(ref[3])
    else:
        x0, y0 = float(p0[0]), float(p0[1])
        x1, y1 = float(p1[0]), float(p1[1])
    rlen = math.hypot(x1 - x0, y1 - y0)
    if rlen <= 1e-9:
        return (x0, y0, x1, y1, 0.0,
                math.hypot(float(p1[0]) - float(p0[0]), float(p1[1]) - float(p0[1])))
    ux, uy = (x1 - x0) / rlen, (y1 - y0) / rlen
    off = (float(p0[0]) - x0) * ux + (float(p0[1]) - y0) * uy
    return x0, y0, x1, y1, off, rlen


def _dash_runs(total, pattern, phase):
    """把 [0,total] 按起始相位 phase 切成周期墨段；phase=0 时与 Qt dash 一致。"""
    per = float(sum(pattern))
    if per <= 1e-9 or total <= 0.0:
        return [(0.0, max(0.0, total))] if total > 0.0 else []
    out = []
    pos = -(phase % per)          # 从包含起点的循环开始走
    guard = 0
    while pos < total and guard < 200000:
        guard += 1
        for k in range(0, len(pattern), 2):
            d = pattern[k]
            if pos + d > 0.0 and pos < total:
                out.append((max(0.0, pos), min(total, pos + d)))
            pos += d
            if k + 1 < len(pattern):
                pos += pattern[k + 1]
    return out


def _draw_dashed_path(painter, pen, pts, pattern, phase):
    """沿折线按弧长 + 起始相位画周期短划（替代 setDashPattern，以便带相位）。"""
    lens = [0.0]
    for i in range(1, len(pts)):
        lens.append(lens[-1] + math.hypot(float(pts[i][0]) - float(pts[i - 1][0]),
                                          float(pts[i][1]) - float(pts[i - 1][1])))
    total = lens[-1]
    if total <= 1e-9:
        return

    def _at(s):
        s = max(0.0, min(total, s))
        for i in range(1, len(lens)):
            if s <= lens[i] + 1e-9:
                seg = lens[i] - lens[i - 1]
                f = 0.0 if seg <= 1e-9 else (s - lens[i - 1]) / seg
                return (float(pts[i - 1][0]) + (float(pts[i][0]) - float(pts[i - 1][0])) * f,
                        float(pts[i - 1][1]) + (float(pts[i][1]) - float(pts[i - 1][1])) * f)
        return (float(pts[-1][0]), float(pts[-1][1]))

    path = QPainterPath()
    for s0, s1 in _dash_runs(total, pattern, phase):
        if s1 - s0 <= 1e-9:
            continue
        a, b = _at(s0), _at(s1)
        path.moveTo(a[0], a[1])
        path.lineTo(b[0], b[1])
    painter.setPen(pen)
    painter.drawPath(path)


def _draw_shape_line(painter, stroke, light=True):
    """以均匀粗细绘制形状线/图形；非形状线返回 False。

    各线型参数见下方分支；dash 图案需补偿 RoundCap（渲染 ≈ 划 2.6w / 间隔 2.6w），
    dashdot 用 0.02w 的极小划 + RoundCap 得到正圆点；图形沿 points 画折线。
    """
    fig = _figure_of(stroke)
    if fig:
        pts = stroke.get("points") or []
        if not pts:
            return True
        w = max(0.5, float(stroke.get("width", 4.0)))
        color = QColor(_pen_display_color(stroke.get("color", "mono"), light))
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        painter.setBrush(Qt.NoBrush)
        pen = QPen(color, w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        ink = _fig_ink_pts(fig, pts)
        # 退化残段（1 点/重合）：画成小圆点，不能静默丢弃。
        degenerate = bool(ink) and (len(ink) < 2 or all(
            abs(q[0] - ink[0][0]) < 0.01 and abs(q[1] - ink[0][1]) < 0.01 for q in ink))
        if degenerate:
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            rr = max(1.5, w * 0.5)
            painter.drawEllipse(QPointF(ink[0][0], ink[0][1]), rr, rr)
            painter.setBrush(Qt.NoBrush)
        elif _fig_dashed(fig):
            # 渐近线/准线/被遮挡棱：与菜单"虚线"同一 dash 图案，并带 pat 相位。
            _z0x, _z0y, _z1x, _z1y, poff, _rl = _pattern_axis(stroke, ink)
            _draw_dashed_path(painter, pen, ink, [w * 1.6, w * 3.6], poff)
        else:
            painter.setPen(pen)
            painter.drawPath(_polyline_path(ink))
        head = _fig_head_pts(fig, pts)
        if head:
            # 头部点（圆心/两焦点）：直径 = 笔宽。
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            rr = max(1.5, w * 0.5)
            for hp in head:
                painter.drawEllipse(QPointF(hp[0], hp[1]), rr, rr)
            painter.setBrush(Qt.NoBrush)
        return True
    style = _line_style_of(stroke)
    if not style:
        return False
    pts = stroke.get("points") or []
    w = max(0.5, float(stroke.get("width", 4.0)))
    color = QColor(_pen_display_color(stroke.get("color", "mono"), light))
    painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
    painter.setBrush(Qt.NoBrush)
    if not pts:
        return True
    x0, y0 = float(pts[0][0]), float(pts[0][1])
    x1, y1 = float(pts[-1][0]), float(pts[-1][1])
    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy)
    if length < 1e-6:
        # 退化（按下即松开/两点重合）：画一个圆点，与手写笔"点状笔迹"一致
        r = max(0.5, w / 2.0)
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(QPointF(x0, y0), r, r)
        painter.setBrush(Qt.NoBrush)
        return True
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux          # 单位法向（波浪振幅 / 双线偏移）
    # 图案相位：有 pat 时片段按原线接回原位（无 pat 则 poff=0）。
    _pax, _pay, _pbx, _pby, poff, rlen = _pattern_axis(stroke, pts)
    if style == "wave":
        amp = w * 0.5
        wave_len = max(10.0, w * 4.0)
        n = max(2, int(math.ceil(length / max(1.5, wave_len / 16.0))))
        path = QPainterPath()
        path.moveTo(x0, y0)
        for i in range(1, n + 1):
            t = i / n
            off = math.sin(2.0 * math.pi * (poff + t * length) / wave_len) * amp
            path.lineTo(x0 + dx * t + nx * off, y0 + dy * t + ny * off)
        painter.setPen(QPen(color, w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(path)
    elif style == "double":
        lw = max(1.0, w * 0.45)
        off = max(1.2, w * 0.5)
        painter.setPen(QPen(color, lw, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for s in (-1.0, 1.0):
            path = QPainterPath()
            path.moveTo(x0 + nx * off * s, y0 + ny * off * s)
            path.lineTo(x1 + nx * off * s, y1 + ny * off * s)
            painter.drawPath(path)
    elif style == "dot":
        r = max(0.5, w / 2.0)
        spacing = max(2.0, w * 2.2)
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        # 点位置按基准轴参数化（绝对 s = k·spacing）→ 擦除后不位移。
        k = int(math.ceil(poff / spacing)) if poff > 0.0 else 0
        while True:
            t = k * spacing - poff
            if t > length + 1e-6:
                break
            if t >= -1e-6:
                tt = max(0.0, t)
                painter.drawEllipse(QPointF(x0 + ux * tt, y0 + uy * tt), r, r)
            k += 1
        painter.setBrush(Qt.NoBrush)
    elif style in ("arrow", "dblarrow", "ray"):
        pen = QPen(color, w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        painter.setPen(pen)
        painter.drawLine(QPointF(x0, y0), QPointF(x1, y1))
        hl, half = _arrow_geometry(w)
        # 箭头钉在原线两端：片段不含该端就不画。
        has_start = abs(poff) < 0.5
        has_end = abs(poff + length - rlen) < 0.5
        if style == "arrow":
            # 起点无箭头
            if has_end:
                _draw_arrow_head(painter, pen, x1, y1, ux, uy, hl, half)
        elif style == "dblarrow":
            if has_end:
                _draw_arrow_head(painter, pen, x1, y1, ux, uy, hl, half)
            if has_start:
                _draw_arrow_head(painter, pen, x0, y0, -ux, -uy, hl, half)
        else:
            # 光线：箭头在原线上均匀分布，数量由原线长度决定。
            n = max(1, int(rlen / _ray_step(w)))
            for i in range(n):
                t = (i + 0.5) * rlen / n - poff
                if -1e-6 <= t <= length + 1e-6:
                    tt = max(0.0, min(length, t))
                    _draw_arrow_head(painter, pen, x0 + ux * tt, y0 + uy * tt,
                                     ux, uy, hl, half)
    elif style == "hatch":
        pen = QPen(color, w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        painter.setPen(pen)
        painter.drawLine(QPointF(x0, y0), QPointF(x1, y1))
        tl, gap = _hatch_geometry(w)
        # 梳齿与主线成 45°、位于前进方向右侧（n=(-uy,ux)），即向后倾斜。
        hx, hy = (-ux + nx) / math.sqrt(2.0), (-uy + ny) / math.sqrt(2.0)
        # 梳齿位置按基准轴参数化 → 擦除后不位移。
        k = int(math.ceil(poff / gap - 0.5)) if poff > 0.0 else 0
        while True:
            s = (k + 0.5) * gap
            t = s - poff
            if t > length + 1e-6 or s > rlen + 1e-6:
                break
            if t >= -1e-6:
                tt = max(0.0, t)
                px, py = x0 + ux * tt, y0 + uy * tt
                painter.drawLine(QPointF(px, py), QPointF(px + hx * tl, py + hy * tl))
            k += 1
    else:
        pen = QPen(color, w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        if style == "line":
            painter.setPen(pen)
            painter.drawLine(QPointF(x0, y0), QPointF(x1, y1))
            return True
        if style == "dash":
            # 划短、间隔宽（RoundCap 各 +w/2）
            pattern = [w * 1.6, w * 3.6]
        else:                 # dashdot：长划 + 正圆点
            # 第三段取极小值：RoundCap 两端各 +w/2 → 总长 ≈ w = 正圆
            pattern = [w * 2.2, w * 3.2, w * 0.02, w * 3.2]
        _draw_dashed_path(painter, pen, [(x0, y0), (x1, y1)], pattern, poff)
    return True


def _build_stroke_outline(stroke):
    """用 perfect-freehand 生成带粗细变化的轮廓路径（缓存到 stroke["_outline"]）。"""
    if get_stroke is None:
        return None
    if _is_shape_stroke(stroke):
        return None   # 形状线/图形是均匀粗细（_draw_shape_line），不生成压力轮廓
    cached = stroke.get("_outline") if stroke.get("id") is not None else None
    if cached is not None:
        return cached
    pts = stroke.get("points") or []
    width = float(stroke.get("width", 4.0))
    if not pts or width <= 0:
        return None
    try:
        # 中心线按曲率自适应 CR 密集化（含压力插值），曲线偏差 < _CURVE_TOL。
        dense = _stroke_dense_points_p(pts)
        outline = get_stroke(dense, size=width, thinning=0.5,
                             streamline=0.5, smoothing=0.5,
                             simulate_pressure=False, last=True,
                             cap_start=True, cap_end=True)
    except Exception:
        return None
    if not outline:
        return None
    path = QPainterPath()
    # WindingFill 是自交不镂空的唯一保障，不要改成 OddEvenFill。
    path.setFillRule(Qt.WindingFill)
    path.moveTo(outline[0][0], outline[0][1])
    for x, y in outline[1:]:
        path.lineTo(x, y)
    path.closeSubpath()
    # 不调 path.simplified()：布尔运算单帧可到 40ms，视觉无差异。
    if stroke.get("id") is not None:
        stroke["_outline"] = path
    return path


def _draw_stroke(painter, stroke, light=True):
    """绘制一笔：pen 按逻辑色描边/填充，eraser 用 Clear 擦除。

    注意合成模式跨调用持续：橡皮后必须显式回到 SourceOver。
    点状笔迹用 fillPath 填充，避免被 pen 描边再放大一倍。
    """
    if not stroke or not stroke.get("points"):
        return
    points = stroke["points"]
    width = stroke.get("width", 4.0)
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    is_dot = len(points) == 1 or (max(xs) - min(xs) < 0.01 and max(ys) - min(ys) < 0.01)
    if stroke["op"] == "eraser":
        path = _stroke_path(points, width)
        painter.setCompositionMode(QPainter.CompositionMode_Clear)
        if is_dot:
            painter.fillPath(path, QColor(Qt.transparent))
        else:
            # 显式 NoBrush：防上一笔 setBrush 残留填充。
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(Qt.transparent), width,
                                Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(path)
    else:
        # 形状线与图形：均匀粗细，走独立渲染
        if _is_shape_stroke(stroke):
            _draw_shape_line(painter, stroke, light)
            return
        color = _pen_display_color(stroke.get("color", "mono"), light)
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        if is_dot:
            painter.fillPath(_stroke_path(points, width), QColor(color))
        else:
            outline = _build_stroke_outline(stroke)
            if outline is not None:
                # 粗细变化笔触：填充 perfect-freehand 轮廓
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(color))
                painter.drawPath(outline)
                # 重置 brush，避免残留填充后续封闭路径
                painter.setBrush(Qt.NoBrush)
            else:
                # 回退（无库/异常）：固定粗细描边
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor(color), width,
                                    Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                painter.drawPath(_stroke_path(points, width))


# 选择工具统一选中蓝（深浅色一致）
SELECTION_BLUE = "#1E88E5"

# 圈选空间网格格宽（px）：按包围盒入格，剪枝候选。
_SEL_GRID_CELL = 256.0

# ---------- 撤销快照内存控制 ----------
# 点列存紧凑 array('d')（≈24 字节/点，list 约 190）+ "条数 + 字节"双上限裁剪。
_UNDO_MAX_OPS = 400                      # 单页撤销深度硬上限（条，任何设置都不会突破）
_UNDO_BUDGET_BYTES = 24 * 1024 * 1024    # 单页撤销快照内存上限（24MB）
# undo_max_steps 默认值 / 可输入范围（设置页提供 50/30/10，也可手输）
_UNDO_DEFAULT_STEPS = 30
_UNDO_MIN_STEPS = 0
_UNDO_MAX_STEPS = 100
# 紧凑点列中"该点没有压力"的占位值
_NO_PRESSURE = float('nan')


def _pack_points(points):
    """点列 → (array('d'), 维度) 紧凑表示（撤销快照专用）。"""
    if not points:
        return (array.array('d'), 2)
    # 同一笔划可能部分点带压力（橡皮切分边界点只有 x,y）：dim 取"任一点带压力则 3"，
    # 缺压力的点用 NaN 占位。旧实现按首点定 dim 会 IndexError。
    dim = 3 if any(len(p) > 2 for p in points) else 2
    a = array.array('d')
    if dim == 3:
        for p in points:
            a.append(float(p[0]))
            a.append(float(p[1]))
            a.append(float(p[2]) if len(p) > 2 else _NO_PRESSURE)
    else:
        for p in points:
            a.append(float(p[0]))
            a.append(float(p[1]))
    return (a, dim)


def _unpack_points(packed):
    """还原紧凑点列；兼容普通 list[list] 输入。"""
    if not packed:
        return []
    if isinstance(packed, tuple) and len(packed) == 2 and isinstance(packed[0], array.array):
        a, dim = packed
        if dim == 3:
            out = []
            for i in range(0, len(a) - 2, 3):
                if math.isnan(a[i + 2]):      # NaN = 该点原本没有压力
                    out.append([a[i], a[i + 1]])
                else:
                    out.append([a[i], a[i + 1], a[i + 2]])
            return out
        return [[a[i], a[i + 1]] for i in range(0, len(a) - 1, 2)]
    try:
        return [list(p) for p in packed]
    except Exception:
        return []


def _packed_bytes(packed):
    """紧凑点列占用的字节数（预算估算用）；非紧凑表示返回 0（极少见）。"""
    if isinstance(packed, tuple) and packed and isinstance(packed[0], array.array):
        return len(packed[0]) * 8 + 64
    return 0


def _json_default(o):
    """json 序列化兜底：撤销快照里的紧凑点列 array('d') → 普通列表（写 ops 日志用）。"""
    if isinstance(o, array.array):
        return list(o)
    raise TypeError(f"不可序列化的类型: {type(o).__name__}")


def _pack_undo_op(op):
    """把撤销记录的点列换成紧凑编码并估算 _bytes（供预算裁剪）。"""
    t = op.get("type")
    size = 128
    if t == "modify":
        changes = []
        for ch in op.get("changes", []):
            old = ch.get("old") or {}
            new_old = dict(old)
            new_old["points"] = _pack_points(old.get("points") or [])
            size += 160 + _packed_bytes(new_old["points"])
            changes.append({"id": ch.get("id"), "old": new_old})
        out = {"type": "modify", "changes": changes}
    elif t == "delete":
        strokes = []
        for st in op.get("strokes", []):
            packed = _pack_points(st.get("points") or [])
            size += 192 + _packed_bytes(packed)
            strokes.append({"id": st.get("id"), "op": st.get("op", "pen"),
                            "color": st.get("color", ""),
                            "width": float(st.get("width", 4.0)),
                            "style": st.get("style", ""),
                            "pat": st.get("pat"),
                            "points": packed})
        out = {"type": "delete", "strokes": strokes}
    elif t == "erase":
        removed = []
        for it in op.get("removed", []):
            old = it.get("old") or {}
            packed = _pack_points(old.get("points") or [])
            size += 192 + _packed_bytes(packed)
            removed.append({"index": it.get("index", 0), "id": it.get("id", 0),
                            "old": {"op": old.get("op", "pen"),
                                    "color": old.get("color", ""),
                                    "width": float(old.get("width", 4.0)),
                                    "style": old.get("style", ""),
                                    "pat": old.get("pat"),
                                    "points": packed}})
        out = {"type": "erase", "removed": removed,
               "added_ids": list(op.get("added_ids", []))}
    else:
        out = dict(op)
    out["_bytes"] = size
    return out

# ---------- 笔划预烘焙图层 ----------
# 自交路径 + AA 填充极慢（40ms/帧），烘焙成小位图后合成仅 0.27ms；超预算则回退矢量绘制。
# 每笔缓存"墨迹层"与"选中蓝边层"。
_LAYER_BUDGET_BYTES = 96 * 1024 * 1024
# 图层相对笔划包围盒的外扩（px，覆盖抗锯齿边缘与蓝边）
_LAYER_PAD = 2.0
# 选中蓝边的宽度（px）：由墨迹图层做位图膨胀得到（见 _stroke_layer）。
_RIM_WIDTH = 2.0
# 膨胀方向 12 个（每 30°），位图 blit 比宽笔 AA 描边快约 7 倍。
_RIM_DILATE = tuple(
    (_RIM_WIDTH * math.cos(math.pi * i / 6.0),
     _RIM_WIDTH * math.sin(math.pi * i / 6.0)) for i in range(12))
# 旋转/缩放预览分界（毫秒预算）：预计矢量重绘 ≤ 该值走矢量，否则走图层；平移恒走图层。
_PREVIEW_VECTOR_MS_BUDGET = 25.0
_PREVIEW_VECTOR_MS_PER_ELEM = 0.0127


def _polyline_path(points):
    """按点列建折线 QPainterPath（形状线/图形专用，不走 CR 平滑）。"""
    path = QPainterPath()
    if not points:
        return path
    path.moveTo(points[0][0], points[0][1])
    for p in points[1:]:
        path.lineTo(p[0], p[1])
    return path


def _draw_selection_outline(painter, stroke, light=True):
    """选中蓝边：先画宽 width+4 的蓝，再被原笔划覆盖 → 边缘留 2px。"""
    if not stroke or stroke.get("op") != "pen" or not stroke.get("points"):
        return
    points = _fig_ink_pts(_figure_of(stroke), stroke["points"])
    width = stroke.get("width", 4.0)
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    is_dot = len(points) == 1 or (max(xs) - min(xs) < 0.01 and max(ys) - min(ys) < 0.01)
    painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
    if is_dot:
        x, y = points[0][0], points[0][1]
        r = max(0.5, width / 2.0) + 2.0
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(SELECTION_BLUE))
        painter.drawEllipse(QPointF(x, y), r, r)
        # 关键：重置 brush，否则残留蓝色会让后续 drawPath 填充封闭路径
        painter.setBrush(Qt.NoBrush)
    else:
        path = _polyline_path(points) if _is_shape_stroke(stroke) \
            else _stroke_path(points, width)
        painter.setBrush(Qt.NoBrush)
        # 形状线按线型的视觉半宽加宽蓝底（波浪/双实线比线宽更宽，否则蓝边被线本身盖住看不见）
        blue_w = max(width, 2.0 * _shape_extent(stroke)) + 4.0
        painter.setPen(QPen(QColor(SELECTION_BLUE), blue_w,
                            Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(path)


class StrokeStore:
    """笔迹/橡皮的 SQLite 增量存储（支持撤销回滚的会话链）。

    每会话一个 data/canvas_<时间戳>.db：strokes 一笔一行、ops = 持久化撤销栈、meta 存视框等。
    清屏新建空白文件并记 prev_file，撤销清屏时切回旧文件。
    """

    def __init__(self, data_dir):
        self._data_dir = data_dir
        self._conn = None
        self._db_path = None

    def _ensure_dir(self):
        try:
            os.makedirs(self._data_dir, exist_ok=True)
        except Exception as e:
            plugin_logger.debug(f"创建数据目录失败: {e}")

    @property
    def db_path(self):
        return self._db_path

    @property
    def has_session(self):
        return self._conn is not None

    @property
    def data_dir(self):
        """数据目录路径（供多页注册表 pages.json 使用）。"""
        return self._data_dir

    def current_file(self):
        """当前会话文件名（basename）；无会话返回 None。"""
        return os.path.basename(self._db_path) if self._db_path else None

    def _ensure_tables(self):
        """确保三张表存在；老库缺 seq/style/pat/grp 列时迁移补列。"""
        try:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)")
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS strokes("
                " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " op TEXT NOT NULL,"
                " color TEXT,"
                " width REAL,"
                " points TEXT NOT NULL,"
                " seq INTEGER,"
                " style TEXT,"
                " pat TEXT,"
                " grp TEXT,"
                " created_at TEXT)")
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS ops("
                " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " type TEXT NOT NULL,"
                " data TEXT NOT NULL,"
                " created_at TEXT)")
            # 迁移：老库补 seq（回填 = id）、style；seq 保证橡皮碎片保持绘制顺序。
            cols = [r[1] for r in
                    self._conn.execute("PRAGMA table_info(strokes)").fetchall()]
            if "seq" not in cols:
                self._conn.execute("ALTER TABLE strokes ADD COLUMN seq INTEGER")
                self._conn.execute("UPDATE strokes SET seq = id WHERE seq IS NULL")
            if "style" not in cols:
                self._conn.execute("ALTER TABLE strokes ADD COLUMN style TEXT")
            # pat：图案基准轴（擦除前原线两端）→ 擦除后图案位置不变。
            if "pat" not in cols:
                self._conn.execute("ALTER TABLE strokes ADD COLUMN pat TEXT")
            # grp：同一立体图形的分组 id；被橡皮切分时清空。
            if "grp" not in cols:
                self._conn.execute("ALTER TABLE strokes ADD COLUMN grp TEXT")
            self._conn.commit()
        except Exception as e:
            plugin_logger.debug(f"建表失败: {e}")

    def _write_meta(self, key, value):
        try:
            self._conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                               (key, str(value)))
            self._conn.commit()
        except Exception as e:
            plugin_logger.debug(f"写 meta 失败: {e}")

    def _meta_value(self, key, default=""):
        if self._conn is None:
            return default
        try:
            row = self._conn.execute(
                "SELECT value FROM meta WHERE key=?", (key,)).fetchone()
            return row[0] if row else default
        except Exception:
            return default

    def get_frame(self):
        """读视框 (x,y,w,h)；老库返回 None。缩放 = 屏幕宽 / 视框宽，现算不落盘。"""
        if self._conn is None:
            return None
        try:
            vals = [self._meta_value(k, "") for k in
                    ("frame_x", "frame_y", "frame_w", "frame_h")]
            if any(v in ("", None) for v in vals):
                return None
            x, y, w, h = [float(v) for v in vals]
            if w <= 0 or h <= 0:
                return None
            return (x, y, w, h)
        except Exception:
            return None

    def legacy_frame(self):
        """老库等效视框 = 创建时屏幕逻辑尺寸（点列已是逻辑像素）。"""
        try:
            w = float(self._meta_value("screen_width", "0") or 0)
            h = float(self._meta_value("screen_height", "0") or 0)
            if w > 1 and h > 1:
                return (0.0, 0.0, w, h)
        except Exception:
            pass
        return None

    def set_frame(self, x, y, w, h):
        """写**内容视框**（创建时那台屏幕的逻辑矩形；老库首次打开时也用它补写）。"""
        if self._conn is None:
            return
        try:
            self._conn.executemany(
                "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", [
                    ("frame_x", str(float(x))),
                    ("frame_y", str(float(y))),
                    ("frame_w", str(float(w))),
                    ("frame_h", str(float(h))),
                ])
            self._conn.commit()
        except Exception as e:
            plugin_logger.debug(f"写视框失败: {e}")

    def set_view(self, x, y, w, h):
        """写当前视口快照（仅供记录）；映射只用不可变的 frame_*。"""
        if self._conn is None:
            return
        try:
            self._conn.executemany(
                "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", [
                    ("view_x", str(float(x))),
                    ("view_y", str(float(y))),
                    ("view_w", str(float(w))),
                    ("view_h", str(float(h))),
                ])
            self._conn.commit()
        except Exception as e:
            plugin_logger.debug(f"写视口失败: {e}")

    def open_session(self, name):
        """打开指定会话文件（basename）作为当前会话；不存在返回 False。"""
        self.close()
        if not name:
            return False
        path = os.path.join(self._data_dir, name)
        if not os.path.exists(path):
            return False
        try:
            self._db_path = path
            self._conn = sqlite3.connect(path)
            self._ensure_tables()
            return True
        except Exception as e:
            plugin_logger.debug(f"打开会话文件失败: {e}")
            self._conn = None
            self._db_path = None
            return False

    def open_latest(self):
        """恢复最近一次会话文件（跨进程重启后保留上次白板内容与清屏链）。"""
        try:
            names = [n for n in os.listdir(self._data_dir)
                     if n.startswith("canvas_") and n.endswith(".db")]
        except Exception:
            names = []
        if not names:
            return False
        try:
            names.sort(key=lambda n: os.path.getmtime(os.path.join(self._data_dir, n)))
        except Exception:
            pass
        return self.open_session(names[-1])

    def new_session(self, screen_w, screen_h, dpr, mode,
                    prev_file=None, created_by="initial", frame=None):
        """结束当前会话，新建空白会话文件 + 元数据。

        frame=(x,y,w,h) 为视框，新页继承当前页；不写 device_pixel_ratio（缩放现算）。
        prev_file / created_by="clear" 记录清屏链，撤销清屏时据此切回旧文件。
        """
        self.close()
        self._ensure_dir()
        # 文件名毫秒时间戳；同毫秒撞名会互相污染，故追加序号。
        base = int(time.time() * 1000)
        path = os.path.join(self._data_dir, f"canvas_{base}.db")
        n = 1
        while os.path.exists(path) or os.path.exists(path + "-wal"):
            path = os.path.join(self._data_dir, f"canvas_{base}_{n}.db")
            n += 1
        self._db_path = path
        self._conn = sqlite3.connect(path)
        try:
            self._conn.execute("PRAGMA journal_mode=WAL")
        except Exception:
            pass
        self._ensure_tables()
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        self._conn.executemany("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", [
            ("screen_width", str(int(screen_w or 0))),
            ("screen_height", str(int(screen_h or 0))),
            ("mode", str(mode or "")),
            ("created_at", now),
            ("prev_file", str(prev_file or "")),
            ("created_by", str(created_by or "initial")),
        ])
        self._conn.commit()
        if frame:
            try:
                fx, fy, fw, fh = [float(v) for v in frame]
                self.set_frame(fx, fy, fw, fh)
            except Exception:
                pass
        elif screen_w and screen_h:
            # 首次新建：视框 = 当前屏幕（原点 0,0），宽高比即屏幕宽高比
            self.set_frame(0.0, 0.0, float(int(screen_w)), float(int(screen_h)))
        plugin_logger.info(f"新建笔迹会话文件: {path} (created_by={created_by}, prev={prev_file})")
        return path

    def add_stroke(self, op, color, width, points, style="", pat=None, grp=""):
        """增量保存一笔并 commit，返回行 id；style/pat/grp 见字段说明。"""
        if self._conn is None:
            return None
        try:
            cur = self._conn.execute(
                "INSERT INTO strokes(op,color,width,points,style,pat,grp,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (op, color or "", float(width or 0.0),
                 json.dumps(_q_pts(points)), style or "",
                 _pat_json(pat), grp or "",
                 time.strftime("%Y-%m-%d %H:%M:%S")))
            self._conn.commit()
            return int(cur.lastrowid)
        except Exception as e:
            plugin_logger.debug(f"保存笔迹失败: {e}")
            return None

    def delete_stroke(self, stroke_id):
        """删除一笔（撤销"新增"时回滚）。"""
        if self._conn is None:
            return
        try:
            self._conn.execute("DELETE FROM strokes WHERE id=?", (int(stroke_id),))
            self._conn.commit()
        except Exception as e:
            plugin_logger.debug(f"删除笔迹失败: {e}")

    def insert_stroke(self, stroke_id, op, color, width, points, style="", pat=None,
                      grp=""):
        """以显式 id 插入一笔（撤销"擦除"时恢复被擦前的原始笔划，保持 id 顺序）。"""
        if self._conn is None:
            return
        try:
            self._conn.execute(
                "INSERT INTO strokes(id,op,color,width,points,style,pat,grp,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (int(stroke_id), op or "", color or "", float(width or 0.0),
                 json.dumps(_q_pts(points)), style or "",
                 _pat_json(pat), grp or "",
                 time.strftime("%Y-%m-%d %H:%M:%S")))
            self._conn.commit()
        except Exception as e:
            plugin_logger.debug(f"显式插入笔迹失败: {e}")

    def set_all_seq(self, ordered_ids):
        """按内存顺序批量写 seq，保证橡皮碎片重启后仍在原位。"""
        if self._conn is None:
            return
        try:
            self._conn.executemany("UPDATE strokes SET seq=? WHERE id=?",
                                   [(i, int(sid)) for i, sid in enumerate(ordered_ids)])
            self._conn.commit()
        except Exception as e:
            plugin_logger.debug(f"批量写顺序号失败: {e}")

    def update_stroke(self, stroke_id, op, color, width, points, style=None, pat=None,
                      grp=None):
        """整行更新一笔；style/pat/grp 为 None 表示不改，传空表示清除。"""
        if self._conn is None:
            return
        try:
            pts = json.dumps(_q_pts(points))
            sets = ["op=?", "color=?", "width=?", "points=?"]
            args = [op, color or "", float(width or 0.0), pts]
            if style is not None:
                sets.append("style=?")
                args.append(style or "")
            if pat is not None:
                sets.append("pat=?")
                args.append(_pat_json(pat))
            if grp is not None:
                sets.append("grp=?")
                args.append(grp or "")
            args.append(int(stroke_id))
            self._conn.execute("UPDATE strokes SET " + ",".join(sets) +
                               " WHERE id=?", args)
            self._conn.commit()
        except Exception as e:
            plugin_logger.debug(f"更新笔迹失败: {e}")

    def log_op(self, op_type, data):
        """追加一条操作日志（持久化撤销栈），返回行 id；失败返回 None。"""
        if self._conn is None:
            return None
        try:
            cur = self._conn.execute(
                "INSERT INTO ops(type,data,created_at) VALUES(?,?,?)",
                (op_type, json.dumps(data, ensure_ascii=False, default=_json_default),
                 time.strftime("%Y-%m-%d %H:%M:%S")))
            self._conn.commit()
            return int(cur.lastrowid)
        except Exception as e:
            plugin_logger.debug(f"写操作日志失败: {e}")
            return None

    def trim_ops(self, max_rows):
        """只保留最近 `max_rows` 条操作日志（对应"最大撤销步数"）；<=0 时清空。"""
        if self._conn is None:
            return
        try:
            n = int(max_rows)
            if n <= 0:
                self._conn.execute("DELETE FROM ops")
            else:
                self._conn.execute(
                    "DELETE FROM ops WHERE id NOT IN "
                    "(SELECT id FROM ops ORDER BY id DESC LIMIT ?)", (n,))
            self._conn.commit()
        except Exception as e:
            plugin_logger.debug(f"裁剪操作日志失败: {e}")

    def load_ops(self, limit):
        """读最近 limit 条操作日志（升序），每条带 _op_id；损坏行跳过。"""
        if self._conn is None:
            return []
        try:
            rows = self._conn.execute(
                "SELECT id,type,data FROM ops ORDER BY id DESC LIMIT ?",
                (max(0, int(limit)),)).fetchall()
        except Exception as e:
            plugin_logger.debug(f"读取操作日志失败: {e}")
            return []
        out = []
        for oid, tp, data in reversed(rows):
            try:
                d = json.loads(data)
            except Exception:
                continue
            if not isinstance(d, dict):
                continue
            d.setdefault("type", tp)
            d["_op_id"] = int(oid)
            out.append(d)
        return out

    def delete_op(self, op_id):
        """删掉一条操作日志（撤销掉它时调用，保持 ops 表 == 内存撤销栈）。"""
        if self._conn is None or op_id is None:
            return
        try:
            self._conn.execute("DELETE FROM ops WHERE id=?", (int(op_id),))
            self._conn.commit()
        except Exception as e:
            plugin_logger.debug(f"删除操作日志失败: {e}")

    def count_ops(self):
        """当前会话 ops 行数（测试与诊断用）。"""
        if self._conn is None:
            return 0
        try:
            return int(self._conn.execute("SELECT COUNT(*) FROM ops").fetchone()[0])
        except Exception:
            return 0

    def load_all(self):
        """按绘制顺序（COALESCE(seq,id)）读取全部笔迹。"""
        if self._conn is None:
            return []
        try:
            rows = self._conn.execute(
                "SELECT id,op,color,width,points,style,pat,grp FROM strokes "
                "ORDER BY COALESCE(seq, id)").fetchall()
            out = []
            for sid, op, color, width, points, style, pat, grp in rows:
                try:
                    pts = json.loads(points)
                except Exception:
                    continue
                st = {"id": int(sid), "op": op, "color": color,
                      "width": float(width),
                      "style": style or "",
                      "points": [[float(v) for v in p] for p in pts]}
                if grp:
                    st["grp"] = str(grp)
                if pat:
                    try:
                        _pv = json.loads(pat)
                        if _pv and len(_pv) >= 4:
                            st["pat"] = [float(v) for v in _pv[:4]]
                    except Exception:
                        pass
                out.append(st)
            return out
        except Exception as e:
            plugin_logger.debug(f"读取笔迹失败: {e}")
            return []

    def remove_file(self, name):
        """删除一个会话文件（含 -shm/-wal 侧文件）；用于撤销清屏时清理空白文件。"""
        if not name:
            return
        for suffix in ("", "-shm", "-wal"):
            try:
                p = os.path.join(self._data_dir, name + suffix)
                if os.path.exists(p):
                    os.remove(p)
            except Exception as e:
                plugin_logger.debug(f"删除会话文件失败: {name}{suffix}: {e}")

    def close(self):
        if self._conn is not None:
            try:
                self._conn.commit()
                self._conn.close()
            except Exception:
                pass
            self._conn = None


class WhiteboardBackend(QObject):
    """特殊模式笔迹数据 + 离屏烘焙（QQuickImageProvider 消费）。

    笔迹向量存 `_strokes`，变化即递增 imageVersion 触发 QML 刷新；每笔完成经
    StrokeStore 增量落盘。
    """

    imageVersionChanged = Signal()
    selectionChanged = Signal()
    lassoPathChanged = Signal()
    canUndoChanged = Signal()
    pageChanged = Signal()
    thumbsChanged = Signal()
    pageAdded = Signal()
    pageRemoved = Signal(int)
    historyChanged = Signal()
    shapeFinished = Signal()
    solidProjChanged = Signal()
    viewChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._strokes = []
        self._image = QImage()
        self._plain = None       # 无选中版缓存（圈选拖动只叠选中描边，免全量重绘）
        self._active = None
        self._last_pt = None
        self._last_t = None
        self._last_pressure = 0.5
        self._speed_map_enabled = True
        self._speed_map_sens = "standard"
        self._speed_ema = 0.0
        self._start_win = None
        self._base = None        # 进行中笔划底图快照（仅含已完成笔划）
        self._touch_strokes = {}
        self._eraser_clusters = {}
        self._live_seq = 0
        self._active_seq = 0
        self._store = None
        self._screen = (0, 0, 1.0, "")
        self._canvas_size = (1, 1)
        self._frame0 = (0.0, 0.0, 1.0, 1.0)
        self._frame = (0.0, 0.0, 1.0, 1.0)
        self._view_s = 1.0
        self._image_version = 0
        self._light = True
        self._selection = []
        self._sel_active = False
        self._sel_rect = None
        self._sel_poly = None      # 平滑后圈选多边形（判定与显示共用）
        self._sel_poly_raw = None
        self._sel_path = None
        self._sel_color = ""
        self._sel_width = 0
        self._sel_grid = None
        self._fig_origin = None
        self._fig_snap_guide = None
        self._fig_snap_kind = ""
        self._fig_align = ""
        self._scale_aspect_guide = []
        # 两阶段图形状态：种类/两焦点/探针/正在拖的手柄序号（0/1=焦点，-1=自由探针）
        self._tf_kind = ""
        self._tf_foci = None
        self._tf_probe = None
        self._tf_active = -1
        self._tf_probe_dragging = False
        self._sector_last_raw = None
        self._sector_acc = 0.0
        self._sector_sweep_cur = _SECTOR_DEFAULT_DEG
        # 立体第二阶段（升维）：底面顶点；种类在 `_tf_kind`，`_tf_foci` 填底面中心；
        # `_sf_proj`=本次测画方式（画底面时定下）；`_sf_snap`=升维吸附状态
        self._sf_base = None
        self._sf_proj = _SOLID_PROJ_FIXED
        self._sf_snap = ""
        self._sf_apex_dy = None
        self._sf_apex_h = None
        # 坐标系：原点 / _axis_xy_pts() 的 3 点（空间坐标系重画 xy 轴用）/ y 轴长
        self._ax_org = None
        self._ax_pts = None
        self._ax_ylen = 0.0
        self._ax_kind = ""
        # 用户选择的测画方式（仅 _SOLID_PROJ_CHOOSABLE 生效）
        self._solid_proj_mode = _SOLID_PROJ_DEFAULT
        # 多边形随心画：已确认顶点链 / 正在拖边 / 当前鼠标端 / 吸附端点 / 当前内角 / 停在缺口端
        self._pf_pts = None
        self._pf_drawing = False
        self._pf_probe = None
        self._pf_end = None
        self._pf_angle = 0.0
        self._pf_on_end = False
        self._pf_anchor = None
        self._pf_para_ref = None
        self._pf_eq_ref = None
        self._pf_hi = None
        self._pf_hi_gap = False
        self._modify_snapshot = None
        self._modify_base_rect = None   # 拖拽基准矩形
        self._modify_preview = None     # 拖拽变换预览 (sx, sy, dx, dy)；None=无拖拽
        self._rot_center = None
        self._rot_angle = 0.0
        self._sel_rot_deg = 0.0
        self._rscale = None
        self._line_handle = None
        # 轴端点拖拽约束：(原点 x, y, 方向 x, y)；只能沿原方向拖且不越过原点
        self._axis_drag = None
        self._undo_stack = []
        # 撤销上限（设置项 undo_max_steps，对内存栈与 ops 表同时生效；0=关闭）
        self._undo_limit = _UNDO_DEFAULT_STEPS
        self._pages = []
        self._page_index = 0
        self._thumb_version = 0
        self._thumb_cache = {}
        self._hist_thumb_cache = {}
        self._preview_base = None

    def set_store(self, store):
        self._store = store

    def set_screen_info(self, w, h, dpr, mode):
        self._screen = (w, h, dpr or 1.0, mode)
        self._light = (mode == "whiteboard")
        if w and h:
            self._canvas_size = (max(1, int(w)), max(1, int(h)))
            self._fit_view()

    def set_pen_speed_map(self, enabled, sensitivity="standard"):
        """设置速度→粗细映射：enabled=False 固定 pressure=0.5；sensitivity 见 _PEN_SPEED_MAP_CFG。"""
        self._speed_map_enabled = bool(enabled)
        if sensitivity in _PEN_SPEED_MAP_CFG:
            self._speed_map_sens = sensitivity

    def set_canvas_size(self, w, h):
        """设置画布视口尺寸（屏幕逻辑宽高），由 Plugin 接线时传入。"""
        self._canvas_size = (max(1, int(w)), max(1, int(h)))
        self._fit_view()

    # 视框映射（画布坐标 ↔ 屏幕视口坐标）
    # 画布坐标 = 首次落笔那台屏幕的逻辑像素（永不变）；视口 = 当前屏幕逻辑像素。
    # 内容框 frame_* 永不修改，视口由 _fit_view() 从它现算 → 切分辨率不累积。

    def _load_frame(self):
        """取**内容框**：meta 里有就用；老库退化为创建时屏幕尺寸并补写（迁移）。"""
        if self._store is None or not self._store.has_session:
            return None
        fr = self._store.get_frame()
        if fr is not None:
            return fr
        fr = self._store.legacy_frame()
        if fr is not None:
            self._store.set_frame(*fr)    # 老库迁移：补写 frame_* 键
        return fr

    def _fit_view(self):
        """按当前屏幕与内容框计算视口/缩放（分辨率变化时内容居中、不累积）。

        每次都必须从不可变的 frame_* 现算，不能在旧视口上累加。
        """
        sw, sh = float(self._canvas_size[0]), float(self._canvas_size[1])
        fr = self._load_frame()
        if sw <= 1 or sh <= 1 or fr is None:
            self._frame0 = (0.0, 0.0, max(1.0, sw), max(1.0, sh))
            self._frame = self._frame0
            self._view_s = 1.0
            self.viewChanged.emit()
            return
        fx, fy, fw, fh = [float(v) for v in fr]
        self._frame0 = (fx, fy, fw, fh)
        # 等比缩放取两轴较小者 = 内容完整可见；视口比内容框多出的部分两侧均分
        s = min(sw / fw, sh / fh)
        if s <= 0:
            s = 1.0
        view_w, view_h = sw / s, sh / s
        ox = fx + (fw - view_w) / 2.0
        oy = fy + (fh - view_h) / 2.0
        self._frame = (ox, oy, view_w, view_h)
        self._view_s = s
        if abs(view_w - fw) > 1e-6 or abs(view_h - fh) > 1e-6:
            try:
                self._store.set_view(ox, oy, view_w, view_h)
            except Exception:
                pass
            plugin_logger.info(
                "屏幕分辨率变化 → 视口自适应: 内容框 %.1fx%.1f 视口 (%.1f,%.1f) "
                "%.1fx%.1f 缩放=%.4f" % (fw, fh, ox, oy, view_w, view_h, s))
        self.viewChanged.emit()

    def _apply_view(self, painter):
        """把 painter 从"画布坐标"切到"视口坐标"（烘焙图 = 屏幕逻辑尺寸）。"""
        fx, fy = self._frame[0], self._frame[1]
        s = self._view_s
        if s == 1.0 and fx == 0.0 and fy == 0.0:
            return painter
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        painter.scale(s, s)
        painter.translate(-fx, -fy)
        return painter

    def _v2c(self, x, y):
        """视口坐标（QML 鼠标）→ 画布坐标。只换系不取整，落盘时才取 2 位小数。"""
        s = self._view_s
        if s == 1.0 and self._frame[0] == 0.0 and self._frame[1] == 0.0:
            return float(x), float(y)
        return (self._frame[0] + float(x) / s, self._frame[1] + float(y) / s)

    def _c2v(self, x, y):
        """画布坐标 → 视口坐标（QML 绘制/定位用）。"""
        s = self._view_s
        if s == 1.0 and self._frame[0] == 0.0 and self._frame[1] == 0.0:
            return float(x), float(y)
        return ((float(x) - self._frame[0]) * s,
                (float(y) - self._frame[1]) * s)

    def _v2c_poly(self, points):
        """圈选多边形 [[x,y], ...]：视口 → 画布。"""
        return [list(self._v2c(p[0], p[1])) for p in (points or [])]

    def _c2v_pairs(self, points):
        """[[x,y], ...]：画布 → 视口（手柄列表等）。"""
        return [list(self._c2v(p[0], p[1])) for p in (points or [])]

    def _c2v_flat(self, flat):
        """扁平段列表 [x0,y0,x1,y1, ...]：画布 → 视口（引导线等）。"""
        out = []
        vals = list(flat or [])
        for i in range(0, len(vals) - 1, 2):
            vx, vy = self._c2v(vals[i], vals[i + 1])
            out.append(vx)
            out.append(vy)
        return out

    @Property(float, notify=viewChanged)
    def viewScale(self):
        """画布 → 视口缩放（= 屏幕宽 / 视口宽，等价旧 DPR 语义；现算不落盘）。"""
        return float(self._view_s)

    @Property(float, notify=viewChanged)
    def viewOriginX(self):
        """当前视口左上角在画布坐标里的 x（可为负 = 左侧留白，类似 SVG viewBox 起点）。"""
        return float(self._frame[0])

    @Property(float, notify=viewChanged)
    def viewOriginY(self):
        """视框左上角在画布坐标里的 y（可为负 = 上方留白）。"""
        return float(self._frame[1])

    @Property(float, notify=viewChanged)
    def viewFrameWidth(self):
        """**当前视口**宽（画布坐标单位）= 屏幕宽 / 缩放；能比内容框大（两侧留白）。"""
        return float(self._frame[2])

    @Property(float, notify=viewChanged)
    def viewFrameHeight(self):
        """**当前视口**高（画布坐标单位）= 屏幕高 / 缩放。"""
        return float(self._frame[3])

    @Property(float, notify=viewChanged)
    def viewContentWidth(self):
        """**内容框**宽（画布坐标单位）——创建时那台屏幕的宽，永不变；缩放/居中都以它为基准。"""
        return float(self._frame0[2])

    @Property(float, notify=viewChanged)
    def viewContentHeight(self):
        """**内容框**高（画布坐标单位）——创建时那台屏幕的高，永不变。"""
        return float(self._frame0[3])

    def load_strokes(self, strokes):
        """载入既有笔迹并整幅重放（进入特殊模式时恢复上次内容）。

        多页：按 data/pages.json 恢复各页；注册表缺失/损坏时退化为单页。
        """
        self._strokes = list(strokes or [])
        self._drop_focus_stage()
        self._eraser_clusters.clear()
        self._touch_strokes.clear()
        self._active = None
        self._base = None
        self._last_pt = None
        self._pages = []
        self._page_index = 0
        reg = self._load_page_registry()
        if reg and reg.get("pages"):
            # 惰性：只读当前页的笔迹，其余页留 None，切过去时再从其会话文件读回
            # （避免启动时把每一页的全部点列都读进内存，也省掉多页逐一开库的开销）
            for f in reg["pages"]:
                self._pages.append({"file": f, "strokes": None, "undo": []})
            self._page_index = max(0, min(int(reg.get("current", 0) or 0),
                                          len(self._pages) - 1))
            cur = self._pages[self._page_index]["file"]
            if self._store:
                if cur and self._store.open_session(cur):
                    self._pages[self._page_index]["strokes"] = self._store.load_all()
                else:
                    w, h, dpr, mode = self._screen
                    self._store.new_session(w, h, dpr, mode, frame=self._frame0)
                    self._pages[self._page_index]["file"] = self._store.current_file()
                    self._pages[self._page_index]["strokes"] = []
                    self._save_page_registry()
            if self._pages[self._page_index]["strokes"] is None:
                self._pages[self._page_index]["strokes"] = []
            self._strokes = self._pages[self._page_index]["strokes"]
            self._undo_stack = self._pages[self._page_index]["undo"]
        else:
            self._pages = [{"file": self._store.current_file() if self._store else None,
                            "strokes": self._strokes, "undo": self._undo_stack}]
            self._page_index = 0
        self._fit_view()   # 当前页可能换了坐标系（分辨率变过）→ 重算视框/缩放
        self._restore_undo_from_ops()   # 存档也能撤：从 ops 表重建撤销栈
        self._sel_grid = None
        self._plain = None
        self._ensure_image()
        self._render_all()
        self._bump()

    def image(self):
        """当前烘焙图像（供 ImageProvider 返回）。"""
        return self._image

    def _bump(self):
        self._image_version += 1
        self.imageVersionChanged.emit()

    def _bump_thumbs(self):
        """页内容完成性变化 → 失效当前页缩略图缓存并刷新。

        QML 在 thumbVersion 变化时会重取全部页缩略图，故只丢当前页。
        """
        self._thumb_version += 1
        self._thumb_cache.pop(self._page_index, None)
        self.thumbsChanged.emit()

    def page_thumb(self, index, max_h=140):
        """渲染指定页缩略图（供 image://whiteboard/thumb 用），按页缓存。

        当前页用活动笔迹，非当前页惰性从会话文件读回。
        """
        index = int(index)
        if not (0 <= index < len(self._pages)):
            return QImage()
        cached = self._thumb_cache.get(index)
        if cached is not None:
            return cached
        img = self._render_thumb(self._page_strokes(index), max_h)
        self._thumb_cache[index] = img
        return img

    def _render_thumb(self, strokes, max_h=140):
        """把一组笔迹画成缩略图（高 max_h，宽按画板比例）——页面/历史页共用。"""
        max_h = int(max_h)
        cw, ch = self._canvas_size
        if cw <= 0 or ch <= 0:
            cw, ch = 1, 1
        tw = max(1, int(round(max_h * cw / ch)))
        img = QImage(tw, max_h, QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        if strokes:
            p = QPainter(img)
            p.setRenderHint(QPainter.Antialiasing)
            p.scale(tw / cw, max_h / ch)
            self._apply_view(p)
            # 缩略图上笔迹至少 ~2px 可见：4K 画布的细笔迹（4px）缩小 ~15 倍后不足 1px，
            # 几乎不可见；允许适度失真把笔宽抬到缩略图上可辨的粗细。
            min_w = max(2.0 / (tw / cw), 1.0)
            for s in strokes:
                pts = s.get("points") or []
                if not pts:
                    continue
                width = max(float(s.get("width", 4.0)), min_w)
                if s.get("op") == "eraser":
                    path = _stroke_path(pts, width)
                    p.setCompositionMode(QPainter.CompositionMode_Clear)
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(QColor(Qt.transparent), width,
                                  Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                    p.drawPath(path)
                else:
                    color = _pen_display_color(s.get("color", "mono"), self._light)
                    p.setCompositionMode(QPainter.CompositionMode_SourceOver)
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(QColor(color), width,
                                  Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                    p.drawPath(_polyline_path(_fig_ink_pts(_figure_of(s), pts))
                               if _is_shape_stroke(s)
                               else _stroke_path(pts, width))
            p.end()
        return img

    def history_thumb(self, name, max_h=140):
        """历史页面（data 目录里未打开的 canvas_*.db）的缩略图。"""
        name = os.path.basename(str(name or ""))
        if not name or not self._store:
            return QImage()
        path = os.path.join(self._store.data_dir, name)
        try:
            mtime = float(os.path.getmtime(path))
        except Exception:
            return QImage()
        key = (name, mtime, float(max_h))
        cached = self._hist_thumb_cache.get(key)
        if cached is not None:
            return cached
        img = self._render_thumb(self._load_page_strokes_readonly(name), max_h)
        self._hist_thumb_cache[key] = img
        if len(self._hist_thumb_cache) > 48:
            self._hist_thumb_cache.clear()
            self._hist_thumb_cache[key] = img
        return img

    def _page_strokes(self, index):
        """取指定页笔迹：当前页用活动列表，非当前页按需从会话文件只读加载。"""
        if index == self._page_index:
            return self._strokes
        if not (0 <= index < len(self._pages)):
            return []
        page = self._pages[index]
        st = page.get("strokes")
        if st is None:
            st = self._load_page_strokes_readonly(page.get("file"))
        return st

    def _read_page_frame(self, name):
        """只读读任意会话文件的视框（历史页导入继承来源页坐标系）；取不到返回 None。

        **不能**走 store.open_session。
        """
        if not name or not self._store:
            return None
        path = os.path.join(self._store.data_dir, name)
        if not os.path.exists(path):
            return None
        conn = None
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            meta = dict(conn.execute("SELECT key,value FROM meta").fetchall())
            if all(k in meta for k in ("frame_x", "frame_y", "frame_w", "frame_h")):
                fx, fy, fw, fh = [float(meta[k]) for k in
                                  ("frame_x", "frame_y", "frame_w", "frame_h")]
                if fw > 0 and fh > 0:
                    return (fx, fy, fw, fh)
            sw = float(meta.get("screen_width", 0) or 0)
            sh = float(meta.get("screen_height", 0) or 0)
            if sw > 1 and sh > 1:
                return (0.0, 0.0, sw, sh)
        except Exception as e:
            plugin_logger.debug(f"只读读视框失败: {name}: {e}")
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
        return None

    def _load_page_strokes_readonly(self, name):
        """只读打开会话文件并读出全部笔迹（非当前页缩略图用）。

        **不能**走 self._store.open_session（会关掉当前会话连接）。
        """
        if not name or not self._store:
            return []
        path = os.path.join(self._store.data_dir, name)
        if not os.path.exists(path):
            return []
        conn = None
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            rows = conn.execute(
                "SELECT id,op,color,width,points,style,pat FROM strokes "
                "ORDER BY COALESCE(seq, id)").fetchall()
            out = []
            for sid, op, color, width, points, style, pat in rows:
                try:
                    pts = json.loads(points)
                except Exception:
                    continue
                st = {"id": int(sid), "op": op, "color": color,
                      "width": float(width), "style": style or "",
                      "points": [[float(v) for v in p] for p in pts]}
                if pat:
                    try:
                        _pv = json.loads(pat)
                        if _pv and len(_pv) >= 4:
                            st["pat"] = [float(v) for v in _pv[:4]]
                    except Exception:
                        pass
                out.append(st)
            return out
        except Exception as e:
            plugin_logger.debug(f"只读读取页笔迹失败: {name}: {e}")
            return []
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def _release_other_pages(self):
        """释放非当前页常驻笔迹（切页/加页/删页后调用），切回时再从会话文件读回。"""
        if not self._store:
            return
        for i, page in enumerate(self._pages):
            if i == self._page_index:
                continue
            if page.get("strokes") is not None and page.get("file"):
                page["strokes"] = None

    def _prune_sel_layers(self):
        """回收已非选中笔划的 _layer_sel，防止反复选择后图层内存持续增长。"""
        sel = set(self._selection or [])
        for s in self._strokes:
            if s.get("_layer_sel") is not None and s.get("id") not in sel:
                s.pop("_layer_sel", None)

    def _ensure_image(self):
        """确保烘焙画布尺寸正确；不符（含初始）则重建并从向量笔迹重放。"""
        w, h = self._canvas_size
        if self._image.isNull() or self._image.width() != w or self._image.height() != h:
            self._image = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
            self._image.fill(Qt.transparent)
            if self._strokes:
                p = QPainter(self._image)
                p.setRenderHint(QPainter.Antialiasing)
                self._apply_view(p)
                for s in self._strokes:
                    _draw_stroke(p, s, self._light)
                p.end()

    def _next_live_seq(self):
        self._live_seq += 1
        return self._live_seq

    def _live_strokes(self):
        """按开始顺序返回进行中的全部笔划（单指 + 多指 + 合并大橡皮的预览段）。"""
        items = []
        if self._active is not None:
            items.append((self._active_seq, self._active))
        for st in self._touch_strokes.values():
            items.append((st["seq"], st["stroke"]))
        for cid in self._eraser_clusters:
            for _seq, _w, _pts in self._eraser_clusters[cid]["runs"]:
                items.append((_seq, {"op": "eraser", "color": "", "width": _w,
                                     "points": _pts}))
        items.sort(key=lambda it: it[0])
        return [s for _, s in items]

    def _live_begin(self):
        """开始一条进行中的笔划：仅在无其它进行中笔划时拍底图快照。"""
        self._ensure_image()
        if self._base is None:
            self._base = self._image.copy()

    def _live_commit_finish(self):
        """一笔提交后的收尾：重建底图并补画其余进行中笔划；最后一笔结束时清空底图。"""
        if self._live_strokes():
            self._render_all()
            self._base = self._image.copy()
            self._redraw_active()
            self._bump()
        else:
            self._base = None

    def _redraw_active(self):
        """以底图快照为底重画全部进行中笔划（橡皮用 Clear 合成，天然正确）。"""
        lives = self._live_strokes()
        if not lives or self._base is None:
            return
        self._image = self._base.copy()
        p = QPainter(self._image)
        p.setRenderHint(QPainter.Antialiasing)
        self._apply_view(p)
        if self._active is not None:
            self._draw_pf_highlight(p)
        for st in lives:
            _draw_stroke(p, st, self._light)
        if self._active is not None:
            for extra in self._stage_preview_strokes():
                _draw_stroke(p, extra, self._light)
        p.end()

    def _draw_pf_highlight(self, painter):
        """多边形随心画：等长/平行命中的边用蓝色 2px 描边（先铺蓝底、再墨色盖回中间）。"""
        if not self._pf_hi or self._active is None:
            return
        w = max(1.0, float(self._active.get("width", 4.0)))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(SELECTION_BLUE), w + 4.0,
                            Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        segs = self._pf_hi
        for i in range(0, len(segs) - 3, 4):
            painter.drawLine(QPointF(float(segs[i]), float(segs[i + 1])),
                             QPointF(float(segs[i + 2]), float(segs[i + 3])))

    def _invalidate_stroke_cache(self, stroke):
        """笔划几何/样式变化 → 失效其全部派生缓存（轮廓 / 墨迹路径 / 预烘焙图层）。"""
        stroke.pop("_outline", None)
        stroke.pop("_ink_path", None)
        stroke.pop("_layer_ink", None)
        stroke.pop("_layer_sel", None)
        stroke.pop("_layer_res", None)

    def _invalidate_layers(self, strokes=None):
        """仅失效预烘焙图层（显示色变化；轮廓与颜色无关，不失效）。"""
        for s in (self._strokes if strokes is None else strokes):
            s.pop("_layer_ink", None)
            s.pop("_layer_sel", None)
            s.pop("_layer_res", None)

    @staticmethod
    def _translate_stroke_paths(stroke, dx, dy):
        """把缓存路径按精确位移平移，保持与几何一致（否则圈选会按旧位置判定）。"""
        if dx == 0.0 and dy == 0.0:
            return
        t = QTransform()
        t.translate(dx, dy)
        for key in ("_outline", "_ink_path"):
            p = stroke.get(key)
            if p is None:
                continue
            try:
                stroke[key] = t.map(p)
            except Exception:
                stroke.pop(key, None)

    def _shift_stroke_layers(self, strokes, dx, dy):
        """平移提交快速路径：整体搬移已烘焙图层原点，免重烘焙。

        必须取整搬运且整批共用一个位移（整数像素直拷）；位移取 round(d - 残差)，
        残差不一致时返回 False 交回完整重烘焙。
        """
        if not strokes:
            return False
        rx, ry = strokes[0].get("_layer_res", (0.0, 0.0))
        for s in strokes:
            if s.get("_layer_ink") is None:
                return False
            r = s.get("_layer_res", (0.0, 0.0))
            if abs(r[0] - rx) > 1e-6 or abs(r[1] - ry) > 1e-6:
                return False
        ix = int(round(dx - rx))
        iy = int(round(dy - ry))
        nres = (float(ix) - (dx - rx), float(iy) - (dy - ry))
        for s in strokes:
            for key in ("_layer_ink", "_layer_sel"):
                pair = s.get(key)
                if pair is not None:
                    s[key] = (pair[0], pair[1] + ix, pair[2] + iy)
            s["_layer_res"] = nres
            self._translate_stroke_paths(s, dx, dy)
        return True

    def _layer_total_bytes(self):
        """当前页已烘焙图层占用字节数（内存预算用；按需扫描，笔划数很少开销可忽略）。"""
        total = 0
        for s in self._strokes:
            for key in ("_layer_ink", "_layer_sel"):
                pair = s.get(key)
                if pair is not None:
                    img = pair[0]
                    total += img.width() * img.height() * 4
        return total

    def _stroke_layer(self, stroke, kind):
        """取/建笔划的预烘焙图层，返回 (QImage, ox, oy)；返回 None 时调用方回退矢量绘制。

        kind="sel" = 蓝边 + 墨迹合成图层（12 方向位图膨胀 2px 再盖回），减少每帧合成次数。
        """
        if stroke.get("id") is None or stroke.get("op") != "pen":
            return None
        key = "_layer_ink" if kind == "ink" else "_layer_sel"
        cached = stroke.get(key)
        if cached is not None:
            return cached
        pts = stroke.get("points") or []
        width = float(stroke.get("width", 4.0))
        if not pts or width <= 0:
            return None
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        # 外扩：墨迹半径上界 = width*0.75（freehand radius = size*(0.25+0.5p)，p<=1）；
        # 形状线（波浪/双实线）比线宽更宽 → 取线型半宽；再加抗锯齿余量，选中图层再外扩蓝边宽度
        half = max(width * 0.75, _shape_extent(stroke)) + _LAYER_PAD \
            + (_RIM_WIDTH if kind == "sel" else 0.0)
        ox = int(math.floor(min(xs) - half))
        oy = int(math.floor(min(ys) - half))
        lw = max(1, int(math.ceil(max(xs) + half)) - ox)
        lh = max(1, int(math.ceil(max(ys) + half)) - oy)
        if self._layer_total_bytes() + lw * lh * 4 > _LAYER_BUDGET_BYTES:
            return None
        img = QImage(lw, lh, QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        if kind == "sel":
            ink = self._stroke_layer(stroke, "ink")
            if ink is None:
                p.translate(-ox, -oy)
                _draw_selection_outline(p, stroke, self._light)
                _draw_stroke(p, stroke, self._light)
            else:
                ix = float(ink[1] - ox)
                iy = float(ink[2] - oy)
                for ddx, ddy in _RIM_DILATE:
                    p.drawImage(QPointF(ix + ddx, iy + ddy), ink[0])
                p.setCompositionMode(QPainter.CompositionMode_SourceIn)
                p.fillRect(img.rect(), QColor(SELECTION_BLUE))
                p.setCompositionMode(QPainter.CompositionMode_SourceOver)
                p.drawImage(QPointF(ix, iy), ink[0])
        else:
            p.translate(-ox, -oy)
            _draw_stroke(p, stroke, self._light)
        p.end()
        stroke[key] = (img, ox, oy)
        return stroke[key]

    def _blit_stroke(self, painter, stroke, selected, ox=0.0, oy=0.0):
        """把一笔合成进画布：优先 blit 预烘焙图层，无图层时回退矢量绘制。

        纯平移时调用方须把偏移取整，使 drawImage 走位图直拷。
        """
        kind = "sel" if selected else "ink"
        lay = self._stroke_layer(stroke, kind)
        if lay is not None:
            painter.drawImage(QPointF(lay[1] + ox, lay[2] + oy), lay[0])
            return
        if selected:
            _draw_selection_outline(painter, stroke, self._light)
        _draw_stroke(painter, stroke, self._light)

    def _selected_vector_cost(self):
        """选中笔划走矢量重绘的预估耗时（ms），按轮廓元素数估算。"""
        sel = set(self._selection or [])
        total = 0
        for s in self._strokes:
            if s.get("id") in sel and s.get("op") == "pen":
                out = s.get("_outline")
                if out is None:
                    out = _build_stroke_outline(s)
                total += out.elementCount() if out is not None else 0
        return total * _PREVIEW_VECTOR_MS_PER_ELEM

    def _preview_use_vector(self):
        """旋转/缩放预览是否走矢量（清晰）——预计成本在预算内时。"""
        return self._selected_vector_cost() <= _PREVIEW_VECTOR_MS_BUDGET

    def _group_layer_res(self, sel_ids):
        """本批选中笔划共同的栅格残差；不一致时返回 (0,0)（提交会回退重烘焙）。"""
        res = None
        for s in self._strokes:
            if s.get("id") in sel_ids and s.get("op") == "pen":
                r = s.get("_layer_res", (0.0, 0.0))
                if res is None:
                    res = r
                elif abs(r[0] - res[0]) > 1e-6 or abs(r[1] - res[1]) > 1e-6:
                    return (0.0, 0.0)
        return res if res is not None else (0.0, 0.0)

    def _build_preview_base(self):
        """构造拖拽预览底图：只画未选中笔迹（挖除会连带裁掉下方未选中笔迹）。"""
        if self._plain is None or self._plain.isNull():
            self._render_all()
        sel = set(self._selection or [])
        img = QImage(self._plain.width(), self._plain.height(),
                     QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        self._apply_view(p)
        for s in self._strokes:
            if s.get("id") in sel and s.get("op") == "pen":
                continue
            self._blit_stroke(p, s, False)
        p.end()
        self._preview_base = img
        return img

    def _render_all(self):
        """整幅重绘：所有笔迹 + 选中描边，同时缓存无选中版 _plain。"""
        self._ensure_image()
        self._preview_base = None
        w, h = self._image.width(), self._image.height()
        if (self._plain is None or self._plain.isNull()
                or self._plain.width() != w or self._plain.height() != h):
            self._plain = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
        self._plain.fill(Qt.transparent)
        p = QPainter(self._plain)
        p.setRenderHint(QPainter.Antialiasing)
        self._apply_view(p)
        for s in self._strokes:
            self._blit_stroke(p, s, False)
        p.end()
        # 2) 选中版 → _image（复制 plain 再叠加选中描边）
        #    注意：必须「先画蓝色描边(宽+4) 再画墨迹(宽)盖回中间」，否则蓝色会盖住整笔
        #    （_plain 已含墨迹，只画蓝边会通体变蓝）。墨迹盖回后只留 2px 蓝描边。
        self._image = self._plain.copy()
        sel = set(self._selection or [])
        p = QPainter(self._image)
        p.setRenderHint(QPainter.Antialiasing)
        self._apply_view(p)
        for s in self._strokes:
            if s.get("id") in sel and s.get("op") == "pen":
                self._blit_stroke(p, s, True)
        p.end()
        self._prune_sel_layers()

    def _render_selection_overlay(self):
        """以 _plain 为底仅重绘选中描边（同样先蓝边后墨迹盖回，只留 2px 蓝）。"""
        if self._plain is None or self._plain.isNull():
            self._render_all()
            return
        self._image = self._plain.copy()
        sel = set(self._selection or [])
        p = QPainter(self._image)
        p.setRenderHint(QPainter.Antialiasing)
        self._apply_view(p)
        for s in self._strokes:
            if s.get("id") in sel and s.get("op") == "pen":
                self._blit_stroke(p, s, True)
        p.end()
        self._prune_sel_layers()

    def _render_modify_preview(self):
        """拖拽平移/缩放预览：不改向量数据；纯平移 blit 整数偏移图层，缩放按成本选矢量或图层。"""
        if self._plain is None or self._plain.isNull():
            self._render_all()
            return
        if not self._modify_preview:
            self._render_selection_overlay()
            return
        base = self._preview_base
        if base is None or base.isNull():
            base = self._build_preview_base()
        sel = set(self._selection or [])
        sx, sy, dx, dy = self._modify_preview
        x0, y0 = self._modify_base_rect[0], self._modify_base_rect[1]
        img = base.copy()
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        self._apply_view(p)
        if sx == 1.0 and sy == 1.0:
            res = self._group_layer_res(sel)
            odx = float(round(dx - res[0]))
            ody = float(round(dy - res[1]))
            for s in self._strokes:
                if s.get("id") in sel and s.get("op") == "pen":
                    self._blit_stroke(p, s, True, odx, ody)
        else:
            deg = float(self._sel_rot_deg or 0.0)
            rot = abs(deg) > 0.01
            x1, y1 = x0 + dx, y0 + dy
            c1x, c1y = x0 + self._modify_base_rect[2] / 2.0, \
                y0 + self._modify_base_rect[3] / 2.0
            c2x, c2y = x1 + (c1x - x0) * sx, y1 + (c1y - y0) * sy
            p.save()
            if rot:
                p.translate(c2x, c2y)
                p.rotate(deg)
                p.translate(-c2x, -c2y)
            p.translate(x1, y1)
            p.scale(sx, sy)
            p.translate(-x0, -y0)
            if rot:
                p.translate(c1x, c1y)
                p.rotate(-deg)
                p.translate(-c1x, -c1y)
            if self._preview_use_vector():
                for s in self._strokes:
                    if s.get("id") in sel and s.get("op") == "pen":
                        _draw_selection_outline(p, s, self._light)
                        _draw_stroke(p, s, self._light)
            else:
                p.setRenderHint(QPainter.SmoothPixmapTransform, True)
                for s in self._strokes:
                    if s.get("id") in sel and s.get("op") == "pen":
                        self._blit_stroke(p, s, True)
            p.restore()
        p.end()
        self._image = img

    @Slot(str)
    def setMode(self, mode):
        """切换白板/黑板：更新深浅色并重放，使笔迹显示色随之切换。"""
        light = (mode == "whiteboard")
        if light != self._light:
            self._light = light
            self._invalidate_layers()
            self._render_all()
            self._bump()
            self._bump_thumbs()

    @Slot(int, str, float, float, float)
    def beginStroke(self, op, color, width, x, y):
        """开始一笔：op 0=pen 1=eraser；笔点 [x,y,pressure]，pressure 由速度得出。"""
        is_pen = (op == 0)
        x, y = self._v2c(x, y)
        self._active = {"op": "pen" if is_pen else "eraser",
                        "color": color or "", "width": float(width),
                        "points": ([[float(x), float(y), 0.5]] if is_pen
                                   else [[float(x), float(y)]])}
        self._active_seq = self._next_live_seq()
        self._last_pt = (float(x), float(y))
        self._last_t = time.time()
        self._speed_ema = 0.0
        self._last_pressure = 0.5
        self._start_win = []
        self._live_begin()
        if not is_pen:
            self._redraw_active()
            self._bump()

    @Slot(float, float)
    def moveStroke(self, x, y):
        if not self._active:
            return
        cur = self._v2c(x, y)
        if abs(cur[0] - self._last_pt[0]) < 0.5 and abs(cur[1] - self._last_pt[1]) < 0.5:
            return
        prev = self._last_pt
        self._last_pt = cur
        if self._active["op"] == "eraser":
            self._active["points"].append([cur[0], cur[1]])
            if self._base is not None:
                # 橡皮拖动只增量画新段（Clear 可累加）
                p = QPainter(self._image)
                p.setRenderHint(QPainter.Antialiasing)
                p.setCompositionMode(QPainter.CompositionMode_Clear)
                self._apply_view(p)
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(Qt.transparent),
                              float(self._active.get("width", 32.0)),
                              Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawLine(QPointF(prev[0], prev[1]), QPointF(cur[0], cur[1]))
                p.end()
            self._bump()
            return
        # 笔：移动速度 → 压力（EMA 平滑；关闭映射时固定 0.5）。
        now = time.time()
        dt = (now - self._last_t) if self._last_t else 0.016
        self._last_t = now
        dist = math.hypot(cur[0] - prev[0], cur[1] - prev[1])
        inst = (dist / dt) if dt > 0.001 else 0.0
        if self._start_win is not None:
            # 落笔起始：用前 N 段平均速度定起始粗细，之后初始化 EMA。
            self._start_win.append(inst)
            avg = sum(self._start_win) / len(self._start_win)
            self._speed_ema = avg
            if len(self._start_win) >= _PEN_START_SAMPLES:
                self._start_win = None
            if self._speed_map_enabled:
                self._last_pressure = _pressure_from_speed(avg, self._speed_map_sens)
            else:
                self._last_pressure = 0.5
            # 第一个 move：把起点圆头压力同步为起始段压力（起点与笔迹连续，无突兀大圆）
            if len(self._active["points"]) == 1:
                self._active["points"][0][2] = self._last_pressure
        else:
            self._speed_ema = (_PEN_SPEED_MAP_EMA * inst
                               + (1.0 - _PEN_SPEED_MAP_EMA) * self._speed_ema)
            if self._speed_map_enabled:
                p = _pressure_from_speed(self._speed_ema, self._speed_map_sens)
                self._last_pressure = 0.5 * self._last_pressure + 0.5 * p
            else:
                self._last_pressure = 0.5
        self._active["points"].append([cur[0], cur[1], self._last_pressure])
        self._redraw_active()
        self._bump()

    # 多指触控：每指独立 pid/状态，提交与撤销顺序 = 各指抬起顺序。
    # 圈选、图形等其它工具仍走单指路径（QML 只在笔/橡皮启用触控区）。
    @Slot(int, int, str, float, float, float)
    def beginStrokeT(self, pid, op, color, width, x, y):
        """某一指开始一笔（op 0=pen 1=eraser）。"""
        pid = int(pid)
        if pid in self._touch_strokes:
            return
        is_pen = (op == 0)
        x, y = self._v2c(x, y)
        self._touch_strokes[pid] = {
            "stroke": {"op": "pen" if is_pen else "eraser",
                       "color": color or "", "width": float(width),
                       "points": ([[float(x), float(y), 0.5]] if is_pen
                                  else [[float(x), float(y)]])},
            "last_pt": (float(x), float(y)),
            "last_t": time.time(),
            "speed_ema": 0.0,
            "last_pressure": 0.5,
            "start_win": [],
            "seq": self._next_live_seq(),
        }
        self._live_begin()
        if not is_pen:
            self._redraw_active()
            self._bump()

    @Slot(int, float, float)
    def moveStrokeT(self, pid, x, y):
        """某一指移动：追加采样点（压力按该指自己的速度曲线）。"""
        state = self._touch_strokes.get(int(pid))
        if state is None:
            return
        cur = self._v2c(x, y)
        prev = state["last_pt"]
        if abs(cur[0] - prev[0]) < 0.5 and abs(cur[1] - prev[1]) < 0.5:
            return
        state["last_pt"] = cur
        stroke = state["stroke"]
        if stroke["op"] == "eraser":
            stroke["points"].append([cur[0], cur[1]])
            self._redraw_active()
            self._bump()
            return
        now = time.time()
        dt = (now - state["last_t"]) if state["last_t"] else 0.016
        state["last_t"] = now
        dist = math.hypot(cur[0] - prev[0], cur[1] - prev[1])
        first = len(stroke["points"]) == 1
        pressure = _pressure_step(state, dist, dt,
                                  self._speed_map_enabled, self._speed_map_sens)
        if first:
            stroke["points"][0][2] = pressure
        stroke["points"].append([cur[0], cur[1], pressure])
        self._redraw_active()
        self._bump()

    @Slot(int)
    def endStrokeT(self, pid):
        """某一指结束：与单指 endStroke 同一套提交语义（撤销按结束时刻入栈）。"""
        state = self._touch_strokes.pop(int(pid), None)
        if state is None:
            return
        stroke = state["stroke"]
        if stroke.get("points"):
            if stroke["op"] == "pen":
                if len(stroke["points"]) == 1:
                    self._redraw_active()
                    self._bump()
                if self._store:
                    sid = self._store.add_stroke(stroke["op"], stroke.get("color"),
                                                 stroke.get("width", 0.0),
                                                 stroke["points"],
                                                 stroke.get("style", ""))
                    if sid is not None:
                        stroke["id"] = int(sid)
                        self._push_undo({"type": "add", "id": int(sid)})
                self._strokes.append(stroke)
                self._sel_grid = None
                self._plain = None
                self._bump_thumbs()
            else:
                op = self._apply_eraser(stroke)
                if op:
                    self._push_undo(op)
        self._live_commit_finish()

    @Slot(int)
    def cancelStrokeT(self, pid):
        """某一指被取消（如手势被系统打断）：丢弃该指，不落盘。"""
        if self._touch_strokes.pop(int(pid), None) is None:
            return
        self._live_commit_finish()

    @Slot()
    def cancelAllStrokes(self):
        """丢掉全部进行中的笔划（单指 + 多指 + 合并大橡皮）：切换工具/退出特殊模式时用。"""
        self._eraser_clusters.clear()
        self._touch_strokes.clear()
        self._active = None
        self._last_pt = None
        self._base = None

    # 多指合并成"一个大橡皮"：QML 按中心距 <72px 分组，后端按外接圆生成；
    # 宽度变化拆成同宽连续段预览，提交时合成一次擦除（一条撤销）。
    @Slot(int, float, float, float)
    def beginEraserCluster(self, cid, width, x, y):
        cid = int(cid)
        if cid in self._eraser_clusters:
            return
        cx, cy = self._v2c(x, y)
        w = max(float(width), 1.0)
        self._eraser_clusters[cid] = {
            "runs": [[self._next_live_seq(), w, [[cx, cy]]]],
            "width": w,
            "last": (cx, cy),
        }
        self._live_begin()
        self._redraw_active()
        self._bump()

    @Slot(int, float, float, float)
    def moveEraserCluster(self, cid, width, x, y):
        state = self._eraser_clusters.get(int(cid))
        if state is None:
            return
        cx, cy = self._v2c(x, y)
        lx, ly = state["last"]
        if abs(cx - lx) < 0.5 and abs(cy - ly) < 0.5:
            return
        state["last"] = (cx, cy)
        w = max(float(width), 1.0)
        if abs(w - state["width"]) >= 0.75:
            state["width"] = w
            state["runs"].append([self._next_live_seq(), w,
                                  [[lx, ly], [cx, cy]]])
        else:
            state["runs"][-1][2].append([cx, cy])
        self._redraw_active()
        self._bump()

    @Slot(int)
    def endEraserCluster(self, cid):
        """结束大橡皮：把各段合成为**一次**擦除修改（一条撤销）。"""
        state = self._eraser_clusters.pop(int(cid), None)
        if state is None:
            return
        erasers = [{"op": "eraser", "color": "", "width": w, "points": pts}
                   for _seq, w, pts in state["runs"] if pts]
        op = self._apply_erasers(erasers)
        if op:
            self._push_undo(op)
        self._live_commit_finish()

    @Slot(int)
    def cancelEraserCluster(self, cid):
        if self._eraser_clusters.pop(int(cid), None) is not None:
            self._live_commit_finish()

    @Slot()
    def endStroke(self):
        """结束一笔：笔=加入向量并增量落盘；橡皮=真正修改笔迹路径（切分/移除被擦部分）。"""
        if not self._active:
            return
        if self._active["points"]:
            if self._active["op"] == "pen":
                if len(self._active["points"]) == 1:
                    self._redraw_active()
                    self._bump()
                if self._store:
                    a = self._active
                    sid = self._store.add_stroke(a["op"], a.get("color"),
                                                 a.get("width", 0.0), a["points"],
                                                 a.get("style", ""))
                    if sid is not None:
                        a["id"] = int(sid)
                        self._push_undo({"type": "add", "id": int(sid)})
                self._strokes.append(self._active)
                self._sel_grid = None
                self._plain = None
                self._bump_thumbs()
            else:
                # 橡皮：真正修改笔迹路径；未擦到任何笔划时不产生撤销
                op = self._apply_eraser(self._active)
                if op:
                    self._push_undo(op)
        self._active = None
        self._last_pt = None
        self._live_commit_finish()

    @Slot()
    def clearAll(self):
        """擦除全屏：清空并新建空白会话（旧文件保留，撤销清屏时切回）。"""
        prev = self._store.current_file() if self._store else None
        self._strokes = []
        self._sel_grid = None
        self._plain = None
        self._eraser_clusters.clear()
        self._touch_strokes.clear()
        self._active = None
        self._last_pt = None
        self._base = None
        self._selection = []
        self._sel_rect = None
        self._sel_active = False
        self._drop_focus_stage()
        self._ensure_image()
        self._image.fill(Qt.transparent)
        if self._store:
            w, h, dpr, mode = self._screen
            self._store.new_session(w, h, dpr, mode, prev_file=prev, created_by="clear",
                                    frame=self._frame0)
            created = self._store.current_file()
            self._push_undo({"type": "clear", "prev_file": prev, "created_file": created})
            self._sync_current_page_file()
            self._fit_view()
        self._bump()
        self.selectionChanged.emit()
        self._bump_thumbs()

    @Slot()
    def cancelStroke(self):
        """取消进行中的一笔（如切出画布），不落盘。"""
        self._eraser_clusters.clear()
        self._touch_strokes.clear()
        self._active = None
        self._last_pt = None
        self._base = None
        self._fig_origin = None
        self._fig_snap_guide = None
        self._fig_snap_kind = ""
        self._fig_align = ""
        self._drop_focus_stage()

    def finishPendingDrawing(self):
        """切页/退出特殊模式前的收尾：把多阶段图形与多步多边形补完并提交。

        收尾规则与 finishFocusStage 一致，但**不发** shapeFinished。
        """
        if self._pf_pts is None and not self._tf_foci:
            return
        try:
            self.finishFocusStage()
        except Exception:
            plugin_logger.debug("切页/退模式前收尾失败", exc_info=True)

    def _drop_focus_stage(self):
        """放弃两阶段图形/多步多边形的第二阶段（取消笔划/清屏/切页/重新载入时）：只清状态，不提交。"""
        self._tf_kind = ""
        self._tf_foci = None
        self._tf_probe = None
        self._fig_align = ""
        self._tf_active = -1
        self._tf_probe_dragging = False
        self._sector_last_raw = None
        self._sector_acc = 0.0
        self._sf_base = None
        self._sf_proj = _SOLID_PROJ_FIXED
        self._sf_snap = ""
        self._sf_apex_dy = None
        self._sf_apex_h = None
        self._ax_org = None
        self._ax_pts = None
        self._ax_ylen = 0.0
        self._ax_kind = ""
        self._pf_pts = None
        self._pf_drawing = False
        self._pf_probe = None
        self._pf_end = None
        self._pf_angle = 0.0
        self._pf_on_end = False
        self._pf_anchor = None
        self._pf_para_ref = None
        self._pf_eq_ref = None
        self._pf_hi = None
        self._pf_hi_gap = False

    @Slot(str, str, float, float, float)
    def beginLine(self, style, color, width, x, y):
        """开始一个形状（按下）：记录起点，拖动中实时预览。

        数据仍是一笔 op="pen"（线型 style=<id>，图形 "fig:<kind>"）；图形内接于
        起点→当前点定义的辅助矩形。圆/椭圆为特例：起点 = 圆心/中心。
        """
        x, y = self._v2c(x, y)
        if self._tf_foci is not None:
            # 第二阶段：在画布任意位置按下 = 开始拖自由探针（松手才提交，见 endLine）。
            self._begin_focus_probe(-1, x, y)
            return
        if self._pf_pts is not None:
            # 多步多边形流程中：任意位置按下 = 从最近的一端接着画下一条边。
            self._begin_focus_probe(-1, x, y)
            return
        if (style not in _LINE_SHAPES and style not in _SHAPE_KINDS
                and style not in _SOLID_MENU_KINDS
                and style not in _AXIS_MENU_KINDS):
            return
        self._ensure_image()
        self._fig_origin = (float(x), float(y))
        self._fig_snap_guide = None
        self._fig_snap_kind = ""
        self._fig_align = ""
        if style in _AXIS_MENU_KINDS:
            self._ax_org = (float(x), float(y))
            self._ax_pts = None
            self._ax_ylen = 0.0
            self._ax_kind = style
            if style == "spaceaxes":
                self._sf_proj = _solid_proj_for(style, self._solid_proj_mode)
            self._base = self._image.copy()
            self._active = {"op": "pen", "style": _AXIS_ARROW_STYLE, "color": color or "",
                            "width": float(width),
                            "points": [[float(x), float(y)], [float(x), float(y)]]}
            self._last_pt = (float(x), float(y))
            self._redraw_active()
            self._bump()
            return
        if style in _SHAPE_KINDS or style in _SOLID_MENU_KINDS:
            stored = _FIG_PREFIX + style
            if style == "polfree":
                pts = [[float(x), float(y)], [float(x), float(y)]]
            elif style in _SOLID_MENU_KINDS:
                if style in _SOLID_SPHERE_KINDS:
                    # 球：一步成型（拖拽 = 投影半径），测画方式固定正等测。
                    self._sf_proj = _solid_proj_for(style, self._solid_proj_mode)
                    pts = _solid_sphere_strokes(style, float(x), float(y), 0.0,
                                                self._sf_proj)[0]["points"]
                    self._fig_snap_kind = "radius"
                    self._fig_snap_guide = [float(x), float(y), float(x), float(y)]
                else:
                    self._sf_proj = _solid_proj_for(style, self._solid_proj_mode)
                    pts = _solid_base_outline(style, float(x), float(y), float(x), float(y),
                                              self._sf_proj)
                    self._fig_snap_kind = "solidbase"
            else:
                pts = _figure_points(style, float(x), float(y), float(x), float(y))
        else:
            stored = style
            pts = [[float(x), float(y)], [float(x), float(y)]]
        self._base = self._image.copy()
        self._active = {"op": "pen", "style": stored, "color": color or "",
                        "width": float(width), "points": pts}
        self._last_pt = (float(x), float(y))
        self._redraw_active()
        self._bump()

    @Slot(float, float)
    def moveLine(self, x, y):
        """拖动中：终点跟随鼠标（线型只改第二点；图形按辅助矩形重算轮廓）。"""
        x, y = self._v2c(x, y)
        if self._tf_foci is not None and (self._tf_probe is not None
                                          or self._tf_kind in _AXIS_MENU_KINDS):
            # 第二阶段自由探针 → 实时重算形状。
            # ⚠️ 坐标系第二步按下时刻意不写 `_tf_probe`，这里不能只看它，否则会误走 _move_axes。
            self._drag_focus_probe(x, y)
            return
        if self._pf_drawing:
            self._drag_focus_probe(x, y)
            return
        if not self._active or not _is_shape_stroke(self._active):
            return
        if self._ax_org is not None and self._active.get("style") == _AXIS_ARROW_STYLE:
            self._move_axes(x, y)
            return
        cur = (float(x), float(y))
        if abs(cur[0] - self._last_pt[0]) < 0.5 and abs(cur[1] - self._last_pt[1]) < 0.5:
            return
        self._last_pt = cur
        fig = _figure_of(self._active)
        if fig and self._fig_origin:
            ox, oy = self._fig_origin
            if fig in _TWO_STAGE_FIGS:
                # 两阶段第一阶段：起点 = 重心，终点 = 一个焦点；另一焦点镜像得到。
                # 两焦点做"横平竖直"就近吸附，引导线为两焦点连线。
                dx, dy = cur[0] - ox, cur[1] - oy
                align = ""
                if abs(dy) <= _FIG_SNAP_PX and abs(dy) <= abs(dx):
                    dy = 0.0
                    align = "h"
                elif abs(dx) <= _FIG_SNAP_PX:
                    dx = 0.0
                    align = "v"
                fx, fy = ox + dx, oy + dy
                self._fig_snap_guide = [ox - dx, oy - dy, fx, fy]
                self._fig_snap_kind = fig
                self._fig_align = align
                self._active["points"] = _figure_points(fig, ox, oy, fx, fy)
            elif fig == "circle":
                self._fig_snap_guide = [ox, oy, cur[0], cur[1]]
                self._fig_snap_kind = "radius" if math.hypot(cur[0] - ox,
                                                             cur[1] - oy) > 1.0 else ""
                self._fig_align = ""
                self._active["points"] = _figure_points("circle", ox, oy, cur[0], cur[1])
            elif fig == "sphere":
                rr_s2 = math.hypot(cur[0] - ox, cur[1] - oy)
                self._fig_snap_guide = [ox, oy, cur[0], cur[1]]
                self._fig_snap_kind = "radius" if rr_s2 > 1.0 else ""
                self._fig_align = ""
                self._active["points"] = _solid_sphere_strokes(
                    "sphere", ox, oy, rr_s2, self._sf_proj)[0]["points"]
            elif fig == "sector":
                dx, dy = cur[0] - ox, cur[1] - oy
                align = ""
                if abs(dy) <= _FIG_SNAP_PX and abs(dy) <= abs(dx):
                    dy = 0.0
                    align = "h"
                elif abs(dx) <= _FIG_SNAP_PX:
                    dx = 0.0
                    align = "v"
                rr_s = math.hypot(dx, dy)
                self._fig_snap_guide = _guide_circle(ox, oy, rr_s) if rr_s > 1.0 else None
                self._fig_snap_kind = "sector" if rr_s > 1.0 else ""
                self._fig_align = align
                self._active["points"] = _figure_points("sector", ox, oy,
                                                        ox + dx, oy + dy)
            elif fig == "para":
                dx, dy = cur[0] - ox, cur[1] - oy
                align = ""
                if abs(dy) <= _FIG_SNAP_PX and abs(dy) <= abs(dx):
                    dy = 0.0
                    align = "h"
                elif abs(dx) <= _FIG_SNAP_PX:
                    dx = 0.0
                    align = "v"
                sfx, sfy = ox + dx, oy + dy
                pvx, pvy, pux, puy, pp, _pX = _parabola_params(ox, oy, sfx, sfy)
                self._fig_snap_guide = [pvx - pp * pux, pvy - pp * puy, sfx, sfy]
                self._fig_snap_kind = "para2"
                self._fig_align = align
                self._active["points"] = _figure_points("para", ox, oy, sfx, sfy)
            elif fig == "polfree":
                dx, dy = cur[0] - ox, cur[1] - oy
                align = ""
                if abs(dy) <= _FIG_SNAP_PX and abs(dy) <= abs(dx):
                    dy = 0.0
                    align = "h"
                elif abs(dx) <= _FIG_SNAP_PX:
                    dx = 0.0
                    align = "v"
                self._fig_snap_guide = None
                self._fig_snap_kind = ""
                self._fig_align = align
                self._active["points"] = [[ox, oy], [ox + dx, oy + dy]]
            elif fig == "rtri":
                rx, ry, rg, rsid = _figure_ray_snap(ox, oy, cur[0], cur[1])
                self._fig_snap_guide = rg
                self._fig_snap_kind = rsid
                self._fig_align = ""
                self._active["points"] = _figure_points("rtri", ox, oy, rx, ry)
            elif _solid_of(fig)[0]:
                proj = self._sf_proj
                # ⚠️ 判据看"底面画法是不是圆"（不能用 _SOLID_SMOOTH_KINDS，圆台不在其中）
                if _SOLID_BASE_KIND.get(fig, "") == "circle":
                    self._fig_snap_guide = [ox, oy, cur[0], cur[1]]
                    self._fig_snap_kind = "solidbase"
                    self._fig_align = ""
                    self._active["points"] = _solid_base_outline(fig, ox, oy, cur[0], cur[1],
                                                                 proj)
                else:
                    sx_f, sy_f, snap_line = _solid_base_snap(fig, ox, oy, cur[0], cur[1], proj)
                    guide = (_solid_base_rect_guide(ox, oy, sx_f, sy_f, proj)
                             if _solid_base_needs_rect(fig) else [])
                    self._fig_snap_guide = (guide + list(snap_line)) if snap_line else guide
                    self._fig_snap_kind = "solidbase"
                    self._fig_align = "fig" if snap_line else ""
                    self._active["points"] = _solid_base_outline(fig, ox, oy, sx_f, sy_f, proj)
            else:
                sx_f, sy_f, guide = _figure_snap(fig, ox, oy, cur[0], cur[1])
                self._fig_snap_guide = guide
                self._fig_snap_kind = fig if guide else ""
                self._fig_align = ""
                self._active["points"] = _figure_points(fig, ox, oy, sx_f, sy_f)
        else:
            self._fig_snap_guide = None
            self._fig_snap_kind = ""
            pts_a = self._active.get("points") or []
            x0a = float(pts_a[0][0]) if pts_a else cur[0]
            y0a = float(pts_a[0][1]) if pts_a else cur[1]
            dx, dy = cur[0] - x0a, cur[1] - y0a
            align = ""
            if abs(dy) <= _FIG_SNAP_PX and abs(dy) <= abs(dx):
                dy = 0.0
                align = "h"
            elif abs(dx) <= _FIG_SNAP_PX:
                dx = 0.0
                align = "v"
            self._fig_align = align
            self._active["points"][1] = [x0a + dx, y0a + dy]
        self._redraw_active()
        self._bump()

    def _end_axes(self, base):
        """坐标系松手：平面直角坐标系直接提交；空间直角坐标系进入第二步。"""
        ox, oy = self._ax_org
        if self._ax_kind == "planeaxes":
            p = self._ax_pts or []
            ok_axis = (len(p) >= 4 and abs(p[1][0] - ox) >= _AXIS_MIN_LEN
                       and abs(p[2][1] - oy) >= _AXIS_MIN_LEN)
            if ok_axis:
                strokes, _hit = self._axes_strokes()
                self._commit_axes(strokes, True)
                return
            self._active = None
            self._base = None
            self._last_pt = None
            self._fig_origin = None
            self._fig_snap_guide = None
            self._fig_snap_kind = ""
            self._fig_align = ""
            self._drop_focus_stage()
            if base is not None:
                self._image = base.copy()
            self._bump()
            self.shapeFinished.emit()
            return
        bpts = self._ax_pts or []
        ok_stage = (len(bpts) == 3
                    and _axis_edge_len(bpts, 0, self._sf_proj) >= _AXIS_MIN_LEN
                    and _axis_edge_len(bpts, 1, self._sf_proj) >= _AXIS_MIN_LEN)
        try:
            if ok_stage:
                self._ax_ylen = _axis_edge_len(bpts, _axis_y_index(bpts, self._sf_proj),
                                              self._sf_proj)
                self._tf_kind = "spaceaxes"
                self._tf_foci = ((ox, oy), (ox, oy))
                self._tf_active = -1
                self._tf_probe = None
                self._fig_origin = None
                self._last_pt = None
                self._refresh_focus_stage()
                return                                  # ← 不发 shapeFinished：仍是形状模式
            self._active = None
            self._base = None
            self._last_pt = None
            self._fig_origin = None
            self._fig_snap_guide = None
            self._fig_snap_kind = ""
            self._fig_align = ""
            self._ax_org = None
            self._ax_pts = None
            self._ax_kind = ""
            if base is not None:
                self._image = base.copy()
            self._bump()
        finally:
            if not ok_stage:
                self.shapeFinished.emit()

    def _move_axes(self, x, y):
        """坐标系拖动中：重算正在画的那根轴（+ 引导线/吸附）。

        ⚠️ 已进入第二步时直接返回：那时拖的是 z 轴，不能回头改 xoy 平面。
        """
        if self._tf_kind in _AXIS_MENU_KINDS:
            return
        ox, oy = self._ax_org
        cur = (float(x), float(y))
        if self._ax_kind == "planeaxes":
            lx, ly = abs(cur[0] - ox), abs(cur[1] - oy)
            self._active["points"] = [[ox - lx, oy], [ox + lx, oy]]
            self._ax_pts = [[ox, oy], [ox + lx, oy], [ox, oy + ly], [ox, oy - ly]]
            self._ax_ylen = ly
            self._fig_snap_guide = None
            self._fig_snap_kind = ""
            self._fig_align = ""
        else:
            sx, sy, guide, hit = _axis_space_xy(ox, oy, cur[0], cur[1], self._sf_proj)
            # 原点严格在鼠标起点、两轴沿相邻两条矩形边 → 用 `_axis_xy_pts`（不是 `_solid_base_pts` 的角点顺序）
            self._ax_pts = _axis_xy_pts(ox, oy, sx, sy, self._sf_proj)
            if len(self._ax_pts) < 3:
                return
            self._active["points"] = _axis_xy_arrows(self._ax_pts)[0]["points"]
            self._fig_snap_guide = guide
            self._fig_snap_kind = "axiseq" if hit else ""
            self._fig_align = ""
        self._redraw_active()
        self._bump()

    def _axes_strokes(self, force_z=False):
        """当前坐标系的全部轴笔划（现算，预览/提交共用）。

        第二步 z 轴拖前不显示；force_z=True（提交路径）时用默认 z 轴补上。
        """
        if not self._ax_pts:
            return [], False
        if self._ax_kind == "planeaxes":
            ox, oy = self._ax_org
            p = self._ax_pts
            if len(p) < 4:
                return [], False
            return _axis_plane_strokes(ox, oy, abs(p[1][0] - ox), abs(p[2][1] - oy)), False
        out = _axis_xy_arrows(self._ax_pts)
        if self._tf_kind == "spaceaxes" and (force_z or self._tf_probe is not None):
            dz, hit = self._axis_z_dy()
            out.append(_axis_z_stroke(self._ax_org[0], self._ax_org[1], dz))
            return out, hit
        return out, False

    def _axis_z_dy(self):
        """z 轴的纸面竖直位移（上为负）+ 是否吸附成"与 y 轴等长"。

        未拖过 → 默认 z = y 轴长、朝上；拖过但太近 → 锁在最小长度。
        """
        ox, oy = self._ax_org
        ylen = float(self._ax_ylen)
        if self._tf_probe is None:
            return -ylen, True
        dz = float(self._tf_probe[1]) - float(oy)
        if abs(dz) < _AXIS_MIN_LEN:
            # 太近 → 长度锁最小（dz > 0 = 鼠标在原点下方 → z 朝下；dz ≤ 0 → 朝上）
            return (_AXIS_MIN_LEN if dz > 1e-9 else -_AXIS_MIN_LEN), False
        if ylen > 1e-6 and abs(abs(dz) - ylen) <= _FIG_SNAP_PX:
            dz = ylen if dz > 0 else -ylen
            return dz, True
        return dz, False

    def _commit_axes(self, strokes, emit_finished):
        """提交坐标系：多根**箭头线**一起落盘（同一个 `grp`、只压一条 add_many 撤销）。"""
        act = self._active
        color = (act or {}).get("color", "")
        width = (act or {}).get("width", 4.0)
        self._drop_focus_stage()
        self._active = None
        self._base = None
        self._last_pt = None
        self._fig_origin = None
        self._fig_snap_guide = None
        self._fig_snap_kind = ""
        self._fig_align = ""
        try:
            if strokes:
                gid = _new_grp()
                ids = []
                for s in strokes:
                    s["op"] = "pen"
                    s["style"] = _AXIS_ARROW_STYLE
                    s["color"] = color
                    s["width"] = width
                    _set_grp(s, gid)
                    self._store_active_stroke(s, undo=False)
                    if s.get("id") is not None:
                        ids.append(int(s["id"]))
                if ids:
                    self._push_undo({"type": "add_many", "ids": ids})
            self._bump()
        finally:
            if emit_finished:
                self.shapeFinished.emit()

    def _store_active_stroke(self, act, undo=True):
        """提交进行中的形状笔划：落盘 + 加入向量 + 失效索引/缩略图；undo=False 时不单独压撤销。"""
        if self._store:
            sid = self._store.add_stroke(
                "pen", act.get("color", ""), act.get("width", 4.0),
                act["points"], act.get("style", ""),
                pat=act.get("pat"), grp=act.get("grp", ""))
            if sid is not None:
                act["id"] = int(sid)
                if undo:
                    self._push_undo({"type": "add", "id": int(sid)})
        self._strokes.append(act)
        self._sel_grid = None
        self._plain = None
        self._bump_thumbs()

    @Slot()
    def endLine(self):
        """松手：提交这条线（过短视为误触丢弃），最后发 shapeFinished 回退工具。

        椭圆/多边形/立体等两阶段图形转入各自流程，不在这里提交。
        """
        if self._tf_foci is not None:
            # 第二阶段中松手（自由探针拖拽结束）→ 按当前位置定下的形状提交并回退工具
            self.endFocusProbe()
            return
        if self._pf_pts is not None:
            self.endFocusProbe()
            return
        act = self._active
        base = self._base
        if self._ax_org is not None and act is not None \
                and act.get("style") == _AXIS_ARROW_STYLE:
            self._end_axes(base)
            return
        fig0 = _figure_of(act) if act else ""
        if fig0 == "para" and self._fig_origin:
            # 抛物线：提交"曲线 + 准线"两笔，只压一条 add_many 撤销。
            ox, oy = self._fig_origin
            head_act = (act.get("points") or []) if act else []
            fx0, fy0 = ((float(head_act[0][0]), float(head_act[0][1]))
                        if head_act else (ox, oy))
            big = math.hypot(fx0 - ox, fy0 - oy) >= 2.0
            self._active = None
            self._last_pt = None
            self._base = None
            self._fig_origin = None
            self._fig_snap_guide = None
            self._fig_snap_kind = ""
            self._fig_align = ""
            try:
                if big:
                    color = act.get("color", "")
                    width = act.get("width", 4.0)
                    ids = []
                    for s in _parabola_figure_strokes(ox, oy, fx0, fy0):
                        s["color"] = color
                        s["width"] = width
                        self._store_active_stroke(s, undo=False)
                        if s.get("id") is not None:
                            ids.append(int(s["id"]))
                    if ids:
                        self._push_undo({"type": "add_many", "ids": ids})
                elif base is not None:
                    self._image = base.copy()
                self._bump()
            finally:
                self.shapeFinished.emit()
            return
        if fig0 == "polfree" and self._fig_origin:
            # 多边形第一条边画完 → 不提交、不回退工具，进入多步绘制。
            ox, oy = self._fig_origin
            pts0 = (act.get("points") or []) if act else []
            p0 = ([float(pts0[0][0]), float(pts0[0][1])] if pts0 else [float(ox), float(oy)])
            p1 = ([float(pts0[1][0]), float(pts0[1][1])] if len(pts0) > 1 else list(p0))
            edge = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            self._fig_origin = None
            self._fig_snap_guide = None
            self._fig_snap_kind = ""
            self._fig_align = ""
            self._last_pt = None
            ok_edge = self._active is not None and edge >= _PF_MIN_EDGE
            try:
                if ok_edge:
                    self._pf_pts = [p0, p1]
                    self._active["points"] = [list(p0), list(p1)]
                    self._redraw_active()
                else:
                    self._active = None
                    self._base = None
                    if base is not None:
                        self._image = base.copy()
                self._bump()
            finally:
                if not ok_edge:
                    self.shapeFinished.emit()
            return
        if fig0 == "sphere" and self._fig_origin:
            # 球：提交 5 笔（轮廓 + 两个椭圆各分实/虚两半），只压一条 add_many 撤销。
            ox, oy = self._fig_origin
            pts_s = (act.get("points") or []) if act else []
            rr_s = (math.hypot(float(pts_s[0][0]) - ox, float(pts_s[0][1]) - oy)
                    if pts_s else 0.0)
            self._active = None
            self._base = None
            self._last_pt = None
            self._fig_origin = None
            self._fig_snap_guide = None
            self._fig_snap_kind = ""
            self._fig_align = ""
            try:
                if act is not None and rr_s >= _SPHERE_MIN_R:
                    color = act.get("color", "")
                    width = act.get("width", 4.0)
                    gid = _new_grp()
                    ids = []
                    for s in _solid_sphere_strokes("sphere", ox, oy, rr_s,
                                                   self._sf_proj or _SOLID_PROJ_DEFAULT):
                        s["color"] = color
                        s["width"] = width
                        _set_grp(s, gid)
                        self._store_active_stroke(s, undo=False)
                        if s.get("id") is not None:
                            ids.append(int(s["id"]))
                    if ids:
                        self._push_undo({"type": "add_many", "ids": ids})
                elif base is not None:
                    self._image = base.copy()
                self._bump()
            finally:
                self.shapeFinished.emit()
            return
        if _solid_of(fig0)[0] and self._fig_origin:
            # 立体第一阶段（底面）画完 → 进入第二阶段（升维），不提交、不回退工具。
            ox, oy = self._fig_origin
            pts_act0 = (act.get("points") or []) if act else []
            bpts = [[float(p[0]), float(p[1])] for p in pts_act0[:-1]]
            self._fig_origin = None
            self._fig_snap_guide = None
            self._fig_snap_kind = ""
            self._fig_align = ""
            self._last_pt = None
            bxs = [p[0] for p in bpts] or [float(ox)]
            bys = [p[1] for p in bpts] or [float(oy)]
            ok_stage = (len(bpts) >= 3
                        and (max(bxs) - min(bxs) >= 2.0 or max(bys) - min(bys) >= 2.0))
            try:
                if ok_stage:
                    self._sf_base = bpts
                    self._tf_kind = fig0
                    self._tf_foci = (_solid_base_centre(bpts),
                                     _solid_base_centre(bpts))
                    self._tf_active = -1
                    self._tf_probe = None
                    self._refresh_focus_stage()
                    return                         # ← 不发 shapeFinished：仍是形状模式
                self._active = None
                self._base = None
                if base is not None:
                    self._image = base.copy()
                self._bump()
            finally:
                if not ok_stage:
                    self.shapeFinished.emit()
            return
        if fig0 in _STAGE_FIGS and self._fig_origin:
            ox, oy = self._fig_origin
            pts_act0 = act.get("points") or []
            if len(pts_act0) >= 2:
                f1 = (float(pts_act0[0][0]), float(pts_act0[0][1]))
                f2 = (float(pts_act0[1][0]), float(pts_act0[1][1]))
                if fig0 == "sector":
                    ok_stage = math.hypot(f2[0] - f1[0], f2[1] - f1[1]) >= _SECTOR_MIN_R
                else:
                    ok_stage = math.hypot(f1[0] - ox, f1[1] - oy) >= _ELLIPSE_MIN_C
                if ok_stage:
                    self._tf_kind = fig0
                    self._tf_foci = (f1, f2)
                    # 默认探针：椭圆=半短轴 max(c,24)，双曲线=渐近线 45°；拖拽后跟鼠标。
                    self._tf_active = -1
                    self._tf_probe = None
                    self._fig_snap_kind = ""
                    self._fig_origin = None
                    self._last_pt = None
                    self._refresh_focus_stage()
                    return                        # ← 不发 shapeFinished：仍是形状模式
        self._active = None
        self._last_pt = None
        self._base = None
        self._fig_origin = None
        self._fig_snap_guide = None
        self._fig_snap_kind = ""
        self._fig_align = ""
        committed = False
        try:
            if act and _is_shape_stroke(act):
                pts_act = act.get("points") or []
                if _figure_of(act):
                    axs = [p[0] for p in pts_act]
                    ays = [p[1] for p in pts_act]
                    big = (max(axs) - min(axs) >= 2.0 or max(ays) - min(ays) >= 2.0)
                else:
                    p0, p1 = pts_act[0], pts_act[1]
                    big = math.hypot(p1[0] - p0[0], p1[1] - p0[1]) >= 2.0
                if big:
                    self._store_active_stroke(act)
                    committed = True
            if not committed and base is not None:
                self._image = base.copy()
            self._bump()
        finally:
            self.shapeFinished.emit()

    def _refresh_axes_stage(self):
        """坐标系第二阶段预览：按当前探针重算三根轴。"""
        strokes, hit = self._axes_strokes()
        if not strokes:
            return
        if self._active is None:
            self._active = {"op": "pen", "style": _AXIS_ARROW_STYLE, "color": "",
                            "width": 4.0, "points": []}
        self._active["style"] = _AXIS_ARROW_STYLE
        self._active["points"] = [list(p) for p in strokes[0]["points"]]
        self._fig_snap_kind = "axiseqz" if hit else ""
        self._fig_align = ""
        self._fig_snap_guide = None
        self._redraw_active()
        self._bump()

    def _focus_stage_probe(self):
        """当前定形探针：用户拖过就用它，否则用默认探针（保证一进第二阶段就有形状看）。"""
        if not self._tf_foci:
            return None
        if self._tf_probe is not None:
            return self._tf_probe
        if self._tf_kind in _AXIS_MENU_KINDS and self._ax_org is not None:
            return (self._ax_org[0], self._ax_org[1] - float(self._ax_ylen))
        if self._sf_base is not None:
            # ⚠️ 三棱台第三步鼠标用于定"切顶面" → 不走默认探针（_sf_cut_rho 自己兜底）。
            if self._sf_stage3():
                return None
            cx, cy = _solid_base_centre(self._sf_base)
            return (cx, cy - _solid_default_h(self._sf_base, self._sf_proj))
        f1, f2 = self._tf_foci
        if self._tf_kind == "sector":
            rx, ry = f2[0] - f1[0], f2[1] - f1[1]
            qx, qy = _sector_rot(rx, ry, _SECTOR_DEFAULT_DEG)
            return (f1[0] + qx, f1[1] + qy)
        cx, cy = (f1[0] + f2[0]) / 2.0, (f1[1] + f2[1]) / 2.0
        if self._tf_kind == "hyp":
            return _hyp_default_probe(cx, cy, f1)
        return _ellipse_default_probe(cx, cy, f1)

    def _stage_preview_strokes(self):
        """进行中的图形所需的追加预览笔划（现算，避免取消/清屏/切页残留脏数据）。"""
        act = self._active or {}
        if (self._ax_org is not None and act.get("style") == _AXIS_ARROW_STYLE):
            strokes, _hit = self._axes_strokes()
            out = []
            for s in strokes[1:]:
                s2 = dict(s)
                s2["color"] = act.get("color", "")
                s2["width"] = act.get("width", 4.0)
                out.append(s2)
            return out
        if _figure_of(act) == "sphere" and self._fig_origin:
            ox, oy = self._fig_origin
            pts0 = act.get("points") or []
            rr_s = (math.hypot(float(pts0[0][0]) - ox, float(pts0[0][1]) - oy)
                    if pts0 else 0.0)
            if rr_s < 1.0:
                return []
            out = []
            for s in _solid_sphere_strokes("sphere", ox, oy, rr_s,
                                           self._sf_proj or _SOLID_PROJ_DEFAULT)[1:]:
                s["color"] = act.get("color", "")
                s["width"] = act.get("width", 4.0)
                out.append(s)
            return out
        if self._sf_base is not None:
            # 未升维（`_tf_probe is None`）不预览：只留底面 + 手柄。
            if self._tf_probe is None:
                return []
            if self._tf_kind in _SOLID_FRUSTUM_KINDS and not self._sf_stage3():
                return []
            out = []
            _dy0, _dz0 = self._sf_solid_params()
            _st0 = (_solid_frustum_strokes(self._tf_kind, self._sf_base, _dz0,
                                           self._sf_proj, _dy0, self._sf_cut_rho())
                    if self._tf_kind in _SOLID_FRUSTUM_KINDS
                    else _solid_strokes(self._tf_kind, self._sf_base, _dz0,
                                        self._sf_proj, _dy0))
            for s in _st0[1:]:
                s["color"] = act.get("color", "")
                s["width"] = act.get("width", 4.0)
                out.append(s)
            return out
        if _figure_of(act) == "para" and self._fig_origin:
            ox, oy = self._fig_origin
            head = act.get("points") or []
            fx0, fy0 = ((float(head[0][0]), float(head[0][1]))
                        if head else (ox, oy))
            s = _parabola_figure_strokes(ox, oy, fx0, fy0)[1]
            s["color"] = act.get("color", "")
            s["width"] = act.get("width", 4.0)
            return [s]
        if self._tf_kind != "hyp" or not self._tf_foci or self._tf_probe is None:
            return []
        probe = self._focus_stage_probe()
        if probe is None:
            return []
        act = self._active or {}
        out = []
        for s in _hyperbola_figure_strokes(self._tf_foci[0], self._tf_foci[1], probe):
            s["color"] = act.get("color", "")
            s["width"] = act.get("width", 4.0)
            out.append(s)
        return out

    def _refresh_focus_stage(self):
        """按两焦点 + 探针重算第二阶段预览与引导线（按 `_tf_kind` 分派）。"""
        if not self._tf_foci:
            return
        if self._sf_base is not None:
            self._refresh_solid_stage()
            return
        if self._tf_kind in _AXIS_MENU_KINDS:
            self._refresh_axes_stage()
            return
        f1, f2 = self._tf_foci
        probe = self._tf_probe
        if self._tf_kind == "sector":
            # 扇形第二阶段：圆心=f1、第一条半径=f2−f1，第二条半径方向=圆心→鼠标。
            cx, cy = float(f1[0]), float(f1[1])
            rx, ry = float(f2[0]) - cx, float(f2[1]) - cy
            rr_s = math.hypot(rx, ry)
            if self._active is not None:
                if probe is None or rr_s <= 1e-9:
                    self._active["points"] = [[cx, cy], [cx + rx, cy + ry]]
                else:
                    sweep = self._sector_sweep(cx, cy, rx, ry, probe)
                    self._active["points"] = _sector_figure_points(cx, cy, rx, ry, sweep)
                self._redraw_active()
            self._fig_snap_guide = _guide_circle(cx, cy, rr_s) if rr_s > 1.0 else None
            self._fig_snap_kind = (("sector2" if probe is not None else "sector")
                                   if rr_s > 1.0 else "")
            self._fig_align = ""
            self._bump()
            return
        if self._tf_kind == "hyp":
            if probe is None:
                self._fig_snap_guide = [f1[0], f1[1], f2[0], f2[1]]
                self._fig_snap_kind = ""
                self._fig_align = ""
            else:
                cx = (f1[0] + f2[0]) / 2.0
                cy = (f1[1] + f2[1]) / 2.0
                cp = _hyp_clamped_probe(f1, f2, probe)
                self._fig_snap_guide = [cx, cy, cp[0], cp[1]]
                self._fig_snap_kind = "hypas"
                self._fig_align = ""
            self._redraw_active()
            self._bump()
            return
        if probe is None:
            if self._active is not None:
                self._active["points"] = [[float(f1[0]), float(f1[1])],
                                          [float(f2[0]), float(f2[1])]]
                self._redraw_active()
            self._fig_snap_guide = [f1[0], f1[1], f2[0], f2[1]]
            self._fig_snap_kind = ""
            self._fig_align = ""
            self._bump()
            return
        if self._active is not None:
            self._active["points"] = _ellipse_figure_points(f1, f2, probe)
            self._redraw_active()
        self._fig_snap_guide = [probe[0], probe[1], f1[0], f1[1],
                                probe[0], probe[1], f2[0], f2[1]]
        self._fig_snap_kind = "ellipse2"
        self._fig_align = ""
        self._bump()

    def _refresh_solid_stage(self):
        """立体图形第二阶段（升维）预览：按当前高度重算可见棱/被遮挡棱。"""
        bpts = self._sf_base or []
        if not bpts:
            return
        frustum = self._tf_kind in _SOLID_FRUSTUM_KINDS
        stage3 = self._sf_stage3()
        dy, height = self._sf_solid_params()
        # 未升维（`_tf_probe is None`）不预览整个图形：只留底面 + 手柄。
        if self._tf_probe is not None and not (frustum and not stage3):
            strokes = (_solid_frustum_strokes(self._tf_kind, bpts, height, self._sf_proj, dy,
                                             self._sf_cut_rho())
                       if frustum else
                       _solid_strokes(self._tf_kind, bpts, height, self._sf_proj, dy))
            if strokes and self._active is not None:
                self._active["style"] = strokes[0]["style"]
                self._active["points"] = [list(p) for p in strokes[0]["points"]]
                self._redraw_active()
        self._fig_snap_kind = ""
        if frustum:
            # 三棱台：蓝色虚线轮廓 = 外层三棱锥的侧棱，提交时由 `_commit_solid` 清掉。
            self._fig_snap_guide = (self._sf_pyramid_guide()
                                    if (stage3 or self._tf_probe is not None) else None)
            if not stage3 and self._tf_probe is not None and self._sf_snap == "right":
                self._fig_snap_kind = "solidright"
        else:
            # 升维引导线：底面中心 → 当前第二个面中心（吸中时是竖直线）。
            cx, cy = _solid_base_centre(bpts)
            px, py = _solid_second_centre(bpts, dy, height, self._sf_proj)
            self._fig_snap_guide = ([cx, cy, px, py]
                                    if (self._tf_probe is not None
                                        and (abs(dy) > 1e-9 or abs(height) > 1.0)) else None)
            # 吸附提示：直柱体「直X棱柱/锥」；正方形底面+高=边长 → 「正六面体」。
            if self._sf_snap in ("cube", "tetra"):
                xs = [float(p[0]) for p in bpts]
                half = max(6.0, (max(xs) - min(xs)) / 2.0 + 12.0)
                self._fig_snap_kind = self._sf_snap
                self._fig_snap_guide = ((self._fig_snap_guide or [])
                                        + [px - half, py, px + half, py])
            elif self._sf_snap == "right":
                self._fig_snap_kind = "solidright"
        self._fig_align = ""
        self._bump()

    def _solid_base_sides(self):
        """底面各条边的长度（在**底面平面**里量 → 与升维高度同一套单位，可直接比较）。"""
        bpts = self._sf_base or []
        if len(bpts) < 3:
            return []
        p3 = [_solid_unproj(p[0], p[1], self._sf_proj) for p in bpts]
        n = len(p3)
        return [math.dist(p3[i][:2], p3[(i + 1) % n][:2]) for i in range(n)]

    def _solid_cube_target(self):
        """正六面体吸附目标高度：底面是正方形时返回边长，否则 None。

        ⚠️ 直四棱锥 / 光滑侧面（圆柱、圆锥）不给此吸附。
        """
        bpts = self._sf_base or []
        if self._tf_kind in _SOLID_SMOOTH_KINDS:
            return None
        if len(bpts) != 4:
            return None
        e = self._solid_base_sides()
        if max(e) - min(e) > 0.01 * max(e):
            return None
        return sum(e) / len(e)

    def _solid_tetra_target(self):
        """正四面体吸附目标高度：底面是正三角形时返回 s·√6/3，否则 None。"""
        bpts = self._sf_base or []
        if len(bpts) != 3:
            return None
        e = self._solid_base_sides()
        if max(e) - min(e) > 0.01 * max(e):
            return None
        return sum(e) / len(e) * math.sqrt(6.0) / 3.0

    def _solid_snap_target(self):
        """升维吸附目标 (高度, 种类)：四棱柱→正六面体、三棱锥→正四面体；四棱锥/台体不吸附。"""
        if self._tf_kind == "tripyramid":
            t = self._solid_tetra_target()
            return (t, "tetra") if t is not None else (None, "")
        if self._tf_kind == "quadpyramid":
            return None, ""
        if self._tf_kind in _SOLID_FRUSTUM_KINDS:
            return None, ""
        t = self._solid_cube_target()
        return (t, "cube") if t is not None else (None, "")

    def _solid_h_snap(self, h):
        """把升维高度按吸附目标就近吸附（保留正负），返回 (高度, 是否吸中, 种类)。"""
        t, kind = self._solid_snap_target()
        if t is None or h == 0.0:
            return h, False, ""
        if abs(abs(h) - t) <= _FIG_SNAP_PX:
            return (t if h > 0.0 else -t), True, kind
        return h, False, ""

    def _solid_height(self):
        """当前升维高度（纸面 px，沿 z，可正可负）。"""
        return self._sf_solid_params()[1]

    def _sf_stage3(self):
        """是否处于三棱台第三步（外层三棱锥已定、正在拖"切顶面"）。"""
        return (self._tf_kind in _SOLID_FRUSTUM_KINDS and self._sf_base is not None
                and self._sf_apex_h is not None)

    def _sf_solid_params(self):
        """当前立体图形的顶点参数 (dy, height)；三棱台第三步用已定下的顶点。"""
        if self._sf_stage3():
            return float(self._sf_apex_dy), float(self._sf_apex_h)
        return self._solid_shift()

    def _sf_goto_cut_stage(self):
        """三棱台第二步松手 → 定下顶点、进入第三步（拖"切顶面"）。"""
        dy, h = self._solid_shift()
        self._sf_apex_dy = float(dy)
        self._sf_apex_h = float(h)
        self._sf_snap = ""
        self._tf_probe = None
        self._tf_probe_dragging = False
        self._refresh_focus_stage()

    def _sf_cut_rho(self):
        """三棱台第三步：鼠标位置 → 顶面收缩比 ρ ∈ [ρmin, 1−ρmin]（未拖过用默认值）。"""
        if not self._sf_stage3() or self._tf_probe is None:
            return _SOLID_FRUSTUM_DEFAULT_RHO
        cx, cy = _solid_base_centre(self._sf_base)
        dy, h = self._sf_solid_params()
        ax, ay = _solid_second_centre(self._sf_base, dy, h, self._sf_proj)
        ux, uy = ax - cx, ay - cy
        ln2 = ux * ux + uy * uy
        if ln2 < 1e-9:
            return _SOLID_FRUSTUM_DEFAULT_RHO
        t = ((float(self._tf_probe[0]) - cx) * ux
             + (float(self._tf_probe[1]) - cy) * uy) / ln2
        return min(1.0 - _SOLID_FRUSTUM_RHO_MIN,
                   max(_SOLID_FRUSTUM_RHO_MIN, 1.0 - t))

    def _sf_pyramid_guide(self):
        """台体第一/二步的蓝色虚线轮廓 = 外层锥体的轮廓线（圆台只连两条母线）。

        切线不存在时退回画轴线。返回扁平段 [x0,y0,x1,y1, ...]。
        """
        bpts = self._sf_base or []
        if not bpts:
            return None
        cx, cy = _solid_base_centre(bpts)
        dy, h = self._sf_solid_params()
        ax, ay = _solid_second_centre(bpts, dy, h, self._sf_proj)
        if self._tf_kind in _SOLID_CFRUSTUM_KINDS:
            _ux, uy, uz, _vx, vy, vz = _solid_proj_coeff(self._sf_proj)
            off = (uy * dy + uz * h, vy * dy + vz * h)
            sil = _solid_cone_sil_idx(self._sf_proj, bpts, off, len(bpts))
            if sil is None:
                return [float(cx), float(cy), ax, ay]
            out = []
            for i in sil:
                out += [float(bpts[i][0]), float(bpts[i][1]), ax, ay]
            return out
        out = []
        for p in bpts:
            out += [float(p[0]), float(p[1]), ax, ay]
        return out if out else None

    def _solid_shift(self):
        """当前第二个面相对底面中心的 3D 平移 (dy, dz)；未拖过时默认沿 z 向上的直柱体。

        吸附：贴近过底面中心的竖直线 → dy=0（直柱体）；竖直且底面为正三角形/正方形
        且高接近目标 → 吸到目标（正四面体/正六面体）。
        """
        self._sf_snap = ""
        bpts = self._sf_base or []
        if not bpts:
            return 0.0, 0.0
        if self._tf_probe is None:
            return 0.0, _solid_default_h(bpts, self._sf_proj)
        cx, cy = _solid_base_centre(bpts)
        t_v, dist_v = _solid_vertical_offset(self._tf_probe, cx, cy, self._sf_proj)
        if dist_v <= _FIG_SNAP_PX:
            dy, dz = 0.0, t_v
            self._sf_snap = "right"
        else:
            dy, dz = _solid_shift_from(cx, cy, self._tf_probe, self._sf_proj)
        # 按住没动（位移极小）→ 压在 1px，避免预览跳空；真提交时由 `_SOLID_MIN_H` 拦误触
        if abs(dz) < 1.0 and abs(dy) < 1.0:
            dz = 1.0 if dz >= 0.0 else -1.0
        if abs(dy) < 1e-9:
            dz2, hit, k2 = self._solid_h_snap(dz)
            if hit:
                dz = dz2
                self._sf_snap = k2
        return dy, dz

    def _commit_solid(self, emit_finished):
        """提交立体图形：底面 + 升维的多笔（可见棱实线/遮挡棱虚线）一次落盘。

        多笔只压一条 add_many 撤销，且同 `grp`（圈选视为整体）。
        """
        kind = self._tf_kind
        bpts = self._sf_base or []
        act = self._active
        self._tf_probe_dragging = False
        frustum = kind in _SOLID_FRUSTUM_KINDS
        stage3 = self._sf_stage3()
        # 三棱台第二步松手（用户自己松手）→ 进入第三步；切工具/切页直接补完。
        if frustum and bpts and not stage3 and emit_finished and self._tf_probe is not None:
            self._sf_goto_cut_stage()
            return
        raw_d = None
        if not stage3 and self._tf_probe is not None and bpts:
            _cx, _cy = _solid_base_centre(bpts)
            raw_d = math.hypot(float(self._tf_probe[0]) - _cx,
                               float(self._tf_probe[1]) - _cy)
        ok_d = stage3 or (raw_d is None) or (raw_d >= _SOLID_MIN_H)
        dy, height = self._sf_solid_params()
        if frustum:
            strokes = (_solid_frustum_strokes(kind, bpts, height, self._sf_proj, dy,
                                              self._sf_cut_rho())
                       if (bpts and ok_d) else [])
        else:
            strokes = (_solid_strokes(kind, bpts, height, self._sf_proj, dy)
                       if (bpts and ok_d) else [])
        color = (act or {}).get("color", "")
        width = (act or {}).get("width", 4.0)
        # 台体预览与最终笔划不一致 → 用提交前快照 _base 重画最终笔划。
        base_img = self._base if frustum else None
        self._drop_focus_stage()
        self._active = None
        self._base = None
        self._last_pt = None
        self._fig_origin = None
        self._fig_snap_guide = None
        self._fig_snap_kind = ""
        self._fig_align = ""
        try:
            if strokes:
                gid = _new_grp()
                ids = []
                for s in strokes:
                    s["color"] = color
                    s["width"] = width
                    _set_grp(s, gid)
                    self._store_active_stroke(s, undo=False)
                    if s.get("id") is not None:
                        ids.append(int(s["id"]))
                if ids:
                    self._push_undo({"type": "add_many", "ids": ids})
                if base_img is not None and not base_img.isNull():
                    self._image = base_img.copy()
                    _p = QPainter(self._image)
                    _p.setRenderHint(QPainter.Antialiasing)
                    self._apply_view(_p)
                    for s in strokes:
                        _draw_stroke(_p, s, self._light)
                    _p.end()
            self._bump()
        finally:
            if emit_finished:
                self.shapeFinished.emit()

    def _sector_sweep(self, cx, cy, rx, ry, probe):
        """扇形第二条半径的带符号圆心角（度）——有状态，拖拽中累计转角可 > 180°。

        首帧取小角一侧；越过 180° 继续增大；转满一圈从 1° 重新开始。
        返回值是吸附后角度（30°/45° 倍数就近吸附），几何与提示共用。
        """
        rr = math.hypot(rx, ry)
        if rr <= 1e-9:
            self._sector_sweep_cur = _SECTOR_DEFAULT_DEG
            return self._sector_sweep_cur
        ux, uy = rx / rr, ry / rr
        mvx, mvy = float(probe[0]) - cx, float(probe[1]) - cy
        ml = math.hypot(mvx, mvy)
        if ml <= 1e-9:
            self._sector_sweep_cur = _SECTOR_DEFAULT_DEG
            return self._sector_sweep_cur
        raw = _sector_angle(ux, uy, mvx / ml, mvy / ml)
        if self._sector_last_raw is None:
            acc = raw
        else:
            d = raw - self._sector_last_raw
            if d > 180.0:
                d -= 360.0
            elif d < -180.0:
                d += 360.0
            acc = self._sector_acc + d
        self._sector_last_raw = raw
        if acc > 360.0 or acc < -360.0:
            sgn = 1.0 if acc >= 0.0 else -1.0
            acc = sgn * ((abs(acc) - _SECTOR_MIN_DEG) % 360.0 + _SECTOR_MIN_DEG)
        disp = acc
        if abs(disp) < _SECTOR_MIN_DEG:
            disp = _SECTOR_MIN_DEG if disp >= 0.0 else -_SECTOR_MIN_DEG
        thr = min(15.0, math.degrees(math.asin(min(1.0, _FIG_SNAP_PX / max(rr, 1e-6)))))
        best = None
        for m in _SECTOR_SNAP_DEGS:
            d2 = abs(abs(acc) - m)
            if d2 <= thr and (best is None or d2 < best[0]):
                best = (d2, m)
        if best is not None:
            disp = (1.0 if acc >= 0.0 else -1.0) * best[1]
        self._sector_acc = acc
        self._sector_sweep_cur = disp
        return disp

    def _sector_angle_display(self):
        """当前扇形预览的圆心角（度）——提示文字「圆心角 xx°」用（无副作用）。"""
        if self._tf_kind != "sector" or not self._tf_foci:
            return _SECTOR_DEFAULT_DEG
        return abs(self._sector_sweep_cur)

    def _pf_begin(self, idx, x, y):
        """开始画下一条边：idx = 0/1 = 按的是哪个手柄（即链的首/尾端）；-1 = 画布任意位置。"""
        pts = self._pf_pts
        if not pts or len(pts) < 2:
            return
        if idx == 0:
            pick = 0
        elif idx == 1:
            pick = len(pts) - 1
        else:
            pick = _pf_nearest_end_idx(pts, x, y)
        if pick == 0:
            self._pf_pts = [[float(p[0]), float(p[1])] for p in reversed(pts)]
        self._pf_drawing = True
        self._tf_probe_dragging = True      # 拖拽中：手柄视觉隐藏（FocusHandles 读它）
        self._pf_probe = [float(x), float(y)]
        self._pf_end = [float(x), float(y)]
        self._pf_angle = 0.0
        self._pf_on_end = False
        self._refresh_polfree()

    def _refresh_polfree(self):
        """按当前鼠标重算正在画的边 + 引导线 + 提示。

        吸附优先级：闭合 > 等长/平行 > 角度；等长与角度可叠加，平行与角度互斥。
        """
        pts = self._pf_pts
        if not pts or len(pts) < 2:
            return
        redraw = False
        if self._pf_drawing and self._pf_probe is not None:
            mx, my = float(self._pf_probe[0]), float(self._pf_probe[1])
            far = pts[0]
            # ③ 先把"角度吸附"的结果算出来（后面三种吸附都要用它 —— 等长可与它共存）
            ang_end, ang_deg = _pf_edge_snap(pts[-2], pts[-1], mx, my)
            # ① 鼠标靠近"另一端还没连线的端点" → 吸上去闭合（至少已有两条边才谈得上闭合）
            on_end = (len(pts) >= 3
                      and math.hypot(mx - far[0], my - far[1]) <= _FIG_SNAP_PX)
            self._fig_align = ""
            self._pf_para_ref = None
            self._pf_eq_ref = None
            self._pf_hi = None
            self._pf_hi_gap = False
            if on_end:
                self._pf_end = [float(far[0]), float(far[1])]
                self._fig_snap_kind = "polfree"
            else:
                # ② 等长/平行（也可与角度吸附组合）
                sol = _pf_snap_solution(pts, (mx, my), ang_end)
                if sol is not None:
                    self._pf_end = [float(sol[0][0]), float(sol[0][1])]
                    self._pf_para_ref = sol[1]
                    self._pf_eq_ref = sol[2]
                    self._pf_hi_gap = bool(sol[3])
                    if sol[1] is not None:
                        self._fig_snap_kind = "pfpara"
                        if sol[2] is not None:
                            self._fig_align = "eq"
                    else:
                        self._fig_snap_kind = "pfeq"
                    self._pf_hi = _pf_highlight_segs(pts, sol)
                else:
                    self._pf_end = [float(ang_end[0]), float(ang_end[1])]
                    self._fig_snap_kind = ""
            # 夹角文字提示 → 文字 = 最终几何内角；锚点距顶点 28 屏幕 px（除以缩放）。
            self._pf_angle = _pf_interior_angle(pts[-2], pts[-1], self._pf_end)
            _vs = self._view_s if self._view_s > 0 else 1.0
            self._pf_anchor = _pf_bisect_pt(pts[-2], pts[-1], self._pf_end,
                                            _PF_HINT_R / _vs)
            self._pf_on_end = on_end
            verts = [[float(p[0]), float(p[1])] for p in pts] + [list(self._pf_end)]
            if self._active is not None:
                self._active["points"] = verts
                redraw = True
            self._fig_snap_guide = ([verts[0][0], verts[0][1], verts[-1][0], verts[-1][1]]
                                    if len(verts) >= 3 else None)
        else:
            verts = [[float(p[0]), float(p[1])] for p in pts]
            if self._active is not None:
                self._active["points"] = verts
                redraw = True
            self._fig_snap_guide = ([verts[0][0], verts[0][1], verts[-1][0], verts[-1][1]]
                                    if len(verts) >= 3 else None)
            self._fig_snap_kind = ""
            self._fig_align = ""
            self._pf_angle = 0.0
            self._pf_anchor = None
            self._pf_para_ref = None
            self._pf_eq_ref = None
            self._pf_hi = None
            self._pf_hi_gap = False
        if redraw:
            self._redraw_active()
        self._bump()

    def _pf_end_drag(self):
        """松开：把这条边接到链上（停在另一端点上则直接闭合提交）。"""
        if not self._pf_drawing:
            return
        self._pf_drawing = False
        self._tf_probe_dragging = False
        pts = self._pf_pts
        if not pts or len(pts) < 2:
            return
        if self._pf_on_end:
            self._pf_commit_closure(True)
            return
        end = self._pf_end or list(pts[-1])
        if math.hypot(end[0] - pts[-1][0], end[1] - pts[-1][1]) >= _PF_MIN_STEP:
            self._pf_pts = [[float(p[0]), float(p[1])] for p in pts] + [list(end)]
        self._pf_probe = None
        self._refresh_polfree()

    def _pf_commit_closure(self, emit_finished):
        """闭合多边形并提交（`emit_finished` = 是否发 shapeFinished 回退工具）。"""
        pts = self._pf_pts
        act = self._active
        self._pf_drawing = False
        self._tf_probe_dragging = False
        close_ok = bool(pts) and len(pts) >= 3 and act is not None
        self._pf_pts = None
        self._pf_probe = None
        self._pf_end = None
        self._pf_angle = 0.0
        self._pf_on_end = False
        self._last_pt = None
        self._fig_origin = None
        # ⚠️ `_base` 不能提前清：下面闭合要用它当底图重画（否则闭合边不显示）。
        try:
            if close_ok:
                verts = [[float(p[0]), float(p[1])] for p in pts]
                verts.append([verts[0][0], verts[0][1]])
                act["points"] = verts
                self._active = act
                self._redraw_active()
                self._store_active_stroke(act)
            self._base = None
            self._active = None
            self._fig_snap_guide = None
            self._fig_snap_kind = ""
            self._fig_align = ""
            self._bump()
        finally:
            if emit_finished:
                self.shapeFinished.emit()

    def _pf_finish(self):
        """多步流程被"切走工具 / 改选其它形状"打断：结束当前边、**直接把缺口闭合**后提交。

        与 `finishFocusStage` 同规则：收尾时**不发 shapeFinished**（用户刚选的工具要保持）。
        只有一条边（没法闭合）时有长度就当一条开链提交，否则丢弃。
        """
        if self._pf_pts is None:
            return
        if self._pf_drawing:
            self._pf_end_drag()
            if self._pf_pts is None:
                return
        pts = [[float(p[0]), float(p[1])] for p in self._pf_pts]
        act = self._active
        self._pf_pts = None
        self._pf_drawing = False
        self._pf_probe = None
        self._pf_end = None
        self._pf_angle = 0.0
        self._pf_on_end = False
        self._tf_probe_dragging = False
        self._last_pt = None
        self._fig_origin = None
        # ⚠️ 同上：`_base` 在 `_redraw_active()` 之后再清，否则看不到闭合后的多边形。
        try:
            if act is not None:
                if len(pts) >= 3:
                    pts.append([pts[0][0], pts[0][1]])
                    act["points"] = pts
                    self._active = act
                    self._redraw_active()
                    self._store_active_stroke(act)
                elif (len(pts) == 2
                      and math.hypot(pts[1][0] - pts[0][0], pts[1][1] - pts[0][1])
                      >= _PF_MIN_EDGE):
                    act["points"] = pts
                    self._store_active_stroke(act)
            self._base = None
            self._active = None
            self._fig_snap_guide = None
            self._fig_snap_kind = ""
            self._fig_align = ""
            self._bump()
        except Exception:
            plugin_logger.debug("多边形随心画收尾失败", exc_info=True)

    @Slot(int, float, float)
    def beginFocusProbe(self, idx, x, y):
        """按下探针（QML 入口）：屏幕视口坐标 → 画布后转内部实现。"""
        cx, cy = self._v2c(x, y)
        self._begin_focus_probe(idx, cx, cy)

    def _begin_focus_probe(self, idx, x, y):
        """按下探针：idx=0/1 为焦点手柄，-1 = 画布任意位置（自由探针）；多边形复用同一入口。"""
        if self._pf_pts is not None:
            self._pf_begin(int(idx), x, y)
            return
        if not self._tf_foci:
            return
        idx = int(idx)
        self._tf_active = idx if 0 <= idx <= 1 else -1
        # 坐标系第二步按下不算拖过（保持 _tf_probe=None），否则按住不动松手会提交 1px z 轴。
        if self._tf_kind not in _AXIS_MENU_KINDS:
            self._tf_probe = (float(x), float(y))
        self._tf_probe_dragging = True
        self._sector_last_raw = None
        self._sector_acc = 0.0
        self._refresh_focus_stage()

    @Slot(float, float)
    def dragFocusProbe(self, x, y):
        """拖探针中（QML 入口）：屏幕视口坐标 → 画布后转内部实现。"""
        cx, cy = self._v2c(x, y)
        self._drag_focus_probe(cx, cy)

    def _drag_focus_probe(self, x, y):
        """拖探针中（手柄或任意位置）：探针跟鼠标 → 实时重算形状。"""
        if self._pf_pts is not None:
            if not self._pf_drawing:
                return
            self._pf_probe = [float(x), float(y)]
            self._refresh_polfree()
            return
        if not self._tf_foci or self._active is None:
            return
        self._tf_probe = (float(x), float(y))
        self._refresh_focus_stage()

    @Slot()
    def endFocusProbe(self):
        """松开探针：提交形状并发 shapeFinished 回退工具；多边形只结束当前边。"""
        if self._pf_pts is not None:
            self._pf_end_drag()
            return
        self._commit_focus_stage(True)

    def finishFocusStage(self):
        """第二阶段被切工具/改选形状打断时收尾：按默认探针补出形状并提交。

        用户已切走工具 → **不发** shapeFinished；拖过探针则保留所见即所得。
        """
        if self._pf_pts is not None:
            self._pf_finish()
            return
        if not self._tf_foci:
            return
        if self._tf_probe is None:
            self._tf_probe = self._focus_stage_probe()
            self._refresh_focus_stage()
        self._commit_focus_stage(False)

    def _commit_focus_stage(self, emit_finished):
        """提交第二阶段定形的图形：椭圆 1 笔 / 双曲线 4 笔（两支 + 两条渐近线）。"""
        kind = self._tf_kind
        foci = self._tf_foci
        if kind in _AXIS_MENU_KINDS:
            strokes, _hit = self._axes_strokes(True)
            self._commit_axes(strokes, emit_finished)
            return
        if self._sf_base is not None:
            self._commit_solid(emit_finished)
            return
        probe = self._focus_stage_probe()
        act = self._active
        self._tf_probe_dragging = False
        self._drop_focus_stage()
        self._active = None
        self._base = None
        self._last_pt = None
        self._fig_origin = None
        self._fig_snap_guide = None
        self._fig_snap_kind = ""
        self._fig_align = ""
        try:
            if kind == "hyp" and foci and probe:
                # 双曲线：4 笔逐笔落盘，只压一条 add_many 撤销。
                color = (act or {}).get("color", "")
                width = (act or {}).get("width", 4.0)
                ids = []
                for s in _hyperbola_figure_strokes(foci[0], foci[1], probe):
                    s["color"] = color
                    s["width"] = width
                    self._store_active_stroke(s, undo=False)
                    if s.get("id") is not None:
                        ids.append(int(s["id"]))
                if ids:
                    self._push_undo({"type": "add_many", "ids": ids})
            elif act and _figure_of(act) in _STAGE_FIGS:
                ink = _fig_ink_pts(_figure_of(act), act.get("points") or [])
                if len(ink) >= 3:
                    self._store_active_stroke(act)
            self._bump()
        finally:
            if emit_finished:
                self.shapeFinished.emit()

    @Property('QVariantList', notify=imageVersionChanged)
    def focusProbeHandles(self):
        """第二阶段手柄位置 [[x,y],…]（屏幕视口坐标，QML 直接定位）。"""
        return self._c2v_pairs(self._focus_probe_handles())

    def _focus_probe_handles(self):
        """两阶段图形第二阶段的手柄（画布坐标）；多边形 = 链的两个未连线端点。"""
        if self._pf_pts is not None and len(self._pf_pts) >= 2:
            return [[float(self._pf_pts[0][0]), float(self._pf_pts[0][1])],
                    [float(self._pf_pts[-1][0]), float(self._pf_pts[-1][1])]]
        if not self._tf_foci:
            return []
        if self._tf_kind in _AXIS_MENU_KINDS and self._ax_org is not None:
            return [[float(self._ax_org[0]), float(self._ax_org[1])]]
        if self._sf_base is not None:
            # 立体第二阶段：只一个手柄，位于底面中心；三棱台第三步改在体心
            # （= 底面中心 + (顶点−底面中心)/4）。
            cx, cy = _solid_base_centre(self._sf_base)
            if self._sf_stage3():
                dy, h = self._sf_solid_params()
                ax, ay = _solid_second_centre(self._sf_base, dy, h, self._sf_proj)
                return [[cx + (ax - cx) / 4.0, cy + (ay - cy) / 4.0]]
            return [[cx, cy]]
        if self._tf_kind == "sector":
            cx, cy = float(self._tf_foci[0][0]), float(self._tf_foci[0][1])
            rx, ry = float(self._tf_foci[1][0]), float(self._tf_foci[1][1])
            return [[(cx + rx) / 2.0, (cy + ry) / 2.0]]
        f = [[float(self._tf_foci[0][0]), float(self._tf_foci[0][1])],
             [float(self._tf_foci[1][0]), float(self._tf_foci[1][1])]]
        if self._tf_probe is not None and 0 <= self._tf_active <= 1:
            f[self._tf_active] = [float(self._tf_probe[0]), float(self._tf_probe[1])]
        return f

    @Property(bool, notify=imageVersionChanged)
    def focusProbeActive(self):
        """是否处于第二阶段（两焦点/扇形半径/多边形端点的手柄可拖）。"""
        return self._pf_pts is not None or self._tf_foci is not None

    @Property(bool, notify=imageVersionChanged)
    def focusProbeDragging(self):
        """是否正在拖探针/边（手柄按下 或 画布上按下拖动）——提示胶囊与手柄隐藏据此判断。"""
        return ((self._pf_pts is not None or self._tf_foci is not None)
                and self._tf_probe_dragging)

    @Property('QVariantList', notify=imageVersionChanged)
    def focusProbePoint(self):
        """当前探针位置 [x,y]（**视口坐标**；没在拖时为空）——提示胶囊在拖手柄时也用它定位。"""
        p = self._focus_probe_point()
        return list(self._c2v(p[0], p[1])) if p else []

    def _focus_probe_point(self):
        """当前探针位置 [x,y]（**画布坐标**；没在拖时为空）。"""
        if self._pf_pts is not None:
            if not self._tf_probe_dragging or not self._pf_probe:
                return []
            return [float(self._pf_probe[0]), float(self._pf_probe[1])]
        if not self._tf_foci or not self._tf_probe_dragging or self._tf_probe is None:
            return []
        return [float(self._tf_probe[0]), float(self._tf_probe[1])]

    @Property(str, notify=imageVersionChanged)
    def focusHandleIcon(self):
        """第二阶段手柄图标：立体/坐标系 = 上下双向箭头，其它 = 移动图标。"""
        if self._sf_base is not None or self._tf_kind in _AXIS_MENU_KINDS:
            return "ic_fluent_arrow_bidirectional_up_down_20_regular"
        return "ic_fluent_arrow_move_20_regular"

    def _solid_mode_changed(self):
        self.solidProjChanged.emit()
        self._bump()

    @Property(str, notify=solidProjChanged)
    def solidProjMode(self):
        """用户选择的测画方式（"iso" 正等测 / "oblique" 斜二测），默认正等测。

        仅对 `_SOLID_PROJ_CHOOSABLE` 生效，按下底面那一刻定下后本次绘制不再变。
        """
        m = self._solid_proj_mode
        return m if m in _SOLID_PROJ_KINDS else _SOLID_PROJ_DEFAULT

    @solidProjMode.setter
    def solidProjMode(self, mode):
        m = str(mode or "")
        if m not in _SOLID_PROJ_KINDS or m == self._solid_proj_mode:
            return
        self._solid_proj_mode = m
        self._solid_mode_changed()

    @Slot(str)
    def setSolidProjMode(self, mode):
        """QML 槽：设置测画方式（与 `solidProjMode` 属性等价，写法更直白）。"""
        self.solidProjMode = mode

    @Property("QVariantList", constant=True)
    def solidProjItems(self):
        """测画方式菜单的条目（顺序即菜单顺序）：正等测在前（默认）、斜二测在后。"""
        return [{"id": k, "name": _SOLID_PROJ_NAMES[k]} for k in _SOLID_PROJ_KINDS]

    @Slot(str, result=bool)
    def solidProjChoosable(self, kind):
        """该立体图形是否支持让用户选测画方式（圆柱 / 圆锥）→ QML 决定是否弹菜单。"""
        return str(kind or "") in _SOLID_PROJ_CHOOSABLE

    @Property(str, notify=imageVersionChanged)
    def focusProbeKind(self):
        """正在定形的图形 id（"ellipse" / "hyp" / "sector" / "polfree"）；不在该阶段为空。"""
        if self._pf_pts is not None:
            return "polfree"
        return self._tf_kind if self._tf_foci else ""

    @Property(int, notify=imageVersionChanged)
    def imageVersion(self):
        return self._image_version

    @Property('QVariantList', notify=imageVersionChanged)
    def figureSnapGuide(self):
        """蓝色虚线引导线，扁平段 [x0,y0,x1,y1, ...]；无引导时为空。"""
        return self._c2v_flat(self._fig_snap_guide)

    @Property(str, notify=imageVersionChanged)
    def figureSnapKind(self):
        """当前等边吸附中的图形 id（tri/rect/pent/hex）；未吸附为空字符串。"""
        return self._fig_snap_kind or ""

    @Property(str, notify=imageVersionChanged)
    def figureSnapName(self):
        """提示文字（等边三角形/正方形/…、平行/等长/闭合形状）；夹角角度文字走 `figureAngleText`。"""
        k = self._fig_snap_kind or ""
        if k == "sector2":
            return "圆心角 %d°" % int(round(self._sector_angle_display()))
        if k == "solidright":
            _kk = _FIG_SOLIDRIGHT_KINDS.get(self._tf_kind, self._tf_kind)
            return "直" + _SOLID_KIND_NAMES.get(_kk, "")
        return _FIG_SNAP_NAMES.get(k, "")

    @Property(str, notify=imageVersionChanged)
    def figureSnapIconKind(self):
        """提示胶囊左侧小图标的图形 id（= `figureSnapKind`，QML 据此决定是否画图标）。"""
        k = self._fig_snap_kind or ""
        if k == "cube":
            return "quadprism"
        if k == "tetra":
            return "tripyramid"
        if k == "radius":
            return _figure_of(self._active) if self._active else ""
        if k == "solidbase":
            return _SOLID_BASE_KIND.get(self._solid_kind_now(), "")
        if k in ("axiseq", "axiseqz"):
            return "pfeq"
        if k == "solidright":
            return _FIG_SOLIDRIGHT_KINDS.get(self._tf_kind, self._solid_kind_now())
        return k

    def _solid_kind_now(self):
        """当前正在画的立体图形 id（底面阶段看 `_active`，升维阶段看 `_sf_base`）；无则空串。"""
        if self._sf_base is not None:
            return self._tf_kind or ""
        act = self._active
        fig = _figure_of(act) if act else ""
        return _solid_of(fig)[0] or ""

    @Property(str, notify=imageVersionChanged)
    def figureAngleText(self):
        """夹角提示文字（多边形拖边时不管哪种吸附都显示）：如「45°」；无则空串。"""
        if self._pf_pts is None or not self._pf_drawing:
            return ""
        return "%d°" % int(round(self._pf_angle))

    @Property('QVariantList', notify=imageVersionChanged)
    def figureAngleAnchor(self):
        """夹角提示胶囊的中心点（视口坐标）= 角平分线上距顶点 **屏幕 28px** 处（空 = 不显示）。"""
        if self._pf_pts is None or not self._pf_drawing or not self._pf_anchor:
            return []
        return list(self._c2v(self._pf_anchor[0], self._pf_anchor[1]))

    @Property('QVariantList', notify=imageVersionChanged)
    def figureSnapHighlight(self):
        """等长/平行吸附命中的"这两边"（扁平段）= 参照边 + 正在画的边。

        由后端直接画进画布图；命中的是缺口连线时改由 QML 引导线层画。
        """
        return self._c2v_flat(self._pf_hi)

    @Property(bool, notify=imageVersionChanged)
    def figureSnapBoldGuide(self):
        """是否命中缺口连线（参与等长/平行吸附时改画成笔迹色实线）。"""
        return bool(self._pf_hi_gap)

    @Property(str, notify=imageVersionChanged)
    def figureGapColor(self):
        """缺口连线的"笔迹显示色"（hex，随深浅色模式解析）；无进行中笔划空串。"""
        act = self._active
        if not act:
            return ""
        return _pen_display_color(act.get("color", "mono"), self._light)

    @Property(float, notify=imageVersionChanged)
    def figureGapWidth(self):
        """缺口连线的"笔迹粗细"（= 当前笔划宽度 × 缩放；无笔划时 0）。"""
        act = self._active
        if not act:
            return 0.0
        s = self._view_s if self._view_s > 0 else 1.0
        return max(0.5, float(act.get("width", 4.0))) * s

    @Property(str, notify=imageVersionChanged)
    def figureAlignKind(self):
        """横平竖直吸附方向："h" / "v" / ""。"""
        return self._fig_align or ""

    @Property(str, notify=imageVersionChanged)
    def figureAlignName(self):
        """第二个提示的文字（吸附确认）：图形 →「水平排列/竖直排列」；线型/扇形/多边形
        第一条边 →「水平/竖直」；立体底面阶段 → 底面图形的吸附名。
        """
        if not self._fig_align:
            return ""
        if self._fig_align == "fig":
            return self._solid_base_snap_name()
        act = self._active
        # 线型笔划 / **扇形第一阶段** / **多边形随心画第一条边** → 措词「水平」/「竖直」
        if (act is not None
                and ((not _figure_of(act) and _line_style_of(act))
                     or _figure_of(act) in ("sector", "polfree"))):
            return _LINE_ALIGN_NAMES.get(self._fig_align, "")
        return _FIG_ALIGN_NAMES.get(self._fig_align, "")

    def _solid_base_snap_name(self):
        """立体图形底面阶段吸附确认的文字（底面画法的吸附名）；不是该阶段返回空串。"""
        act = self._active
        fig = _figure_of(act) if act else ""
        if not _solid_of(fig)[0]:
            return ""
        return _FIG_SNAP_NAMES.get(_SOLID_BASE_KIND.get(fig, ""), "")

    @Property(str, notify=imageVersionChanged)
    def figureAlignIcon(self):
        """第二个提示的左侧小图标 id：横平竖直 = alignh/alignv；
        立体图形底面吸附 = 底面画法本身（tri → 小等边三角形、rect → 小正方形）。"""
        if self._fig_align == "fig":
            act = self._active
            fig = _figure_of(act) if act else ""
            return _SOLID_BASE_KIND.get(fig, "") if _solid_of(fig)[0] else ""
        return _FIG_ALIGN_ICONS.get(self._fig_align or "", "")

    @Property('QVariantList', notify=imageVersionChanged)
    def scaleAspectGuide(self):
        """四角缩放时的"等比例缩放直线" [x0,y0,x1,y1]（QML 画蓝色 1px 虚线）；无则空。"""
        return self._c2v_flat(self._scale_aspect_guide)

    @Property('QVariantMap', constant=True)
    def shapeAspects(self):
        """各图形"等边"所需辅助矩形长宽比（QML 画小图形提示时保持比例用）。

        直角三角的三个"特殊角"提示（rtri30/45/60）也在这里给长宽比 → 提示里的小图标
        就是对应形状的直角三角形（30° 扁、60° 瘦、45° 等腰直角）。
        """
        m = {k: _figure_aspect(k) for k in _SHAPE_KINDS}
        m.update(_FIG_RAY_ASPECTS)
        m.update({"sector": 1.0, "sector2": 1.0, "pfeq": 1.0, "pfpara": 1.0})
        return m

    def _stroke_dense_track(self, stroke, max_gap=None):
        """把笔划中心线按曲率自适应地向心 CR 密集化，返回 (dense, knots)。

        与渲染用 _stroke_path 同一构造（判定所见即画面一致）；knots[i] 为 dense[i]
        对应的原始控制点索引（插值点为 -1），橡皮切分还原稀疏点时需要它。
        """
        points = stroke.get("points") or []
        if not points:
            return [], []
        if _is_shape_stroke(stroke):
            # 形状线/图形：直边折线（CR 会把角拉圆）；圆的圆心不属于轮廓。
            return _polyline_dense_track(
                _fig_ink_pts(_figure_of(stroke), points), max_gap)
        pts, idx = _dedupe_indexed(points)
        if _is_degenerate(pts):
            return [[pts[0][0], pts[0][1]]], [idx[0]]
        dense = [[pts[0][0], pts[0][1]]]
        knots = [idx[0]]
        for s in _cr_segments(pts, max_gap=max_gap):
            n_st = s.steps
            for k in range(1, n_st + 1):
                t = k / n_st
                mt = 1.0 - t
                dense.append([
                    mt ** 3 * s.x0 + 3 * mt * mt * t * s.c1x
                    + 3 * mt * t * t * s.c2x + t ** 3 * s.x1,
                    mt ** 3 * s.y0 + 3 * mt * mt * t * s.c1y
                    + 3 * mt * t * t * s.c2y + t ** 3 * s.y1,
                ])
                knots.append(idx[s.i + 1] if k == n_st else -1)
        return dense, knots

    def _stroke_dense_points(self, stroke):
        """笔划中心线的密集点列（包含/命中判定用）。"""
        return self._stroke_dense_track(stroke)[0]

    def _stroke_bbox(self, stroke, pad=0.0):
        """笔划点包围盒 [x, y, w, h]（可选外扩 pad=宽度/2 以包含笔划厚度）。"""
        pts = stroke.get("points") or []
        if not pts:
            return None
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return [min(xs) - pad, min(ys) - pad,
                max(xs) - min(xs) + pad * 2, max(ys) - min(ys) + pad * 2]

    @staticmethod
    def _split_runs(flags):
        """把标记数组切成连续保留（False）段的 [start, end] 列表。"""
        runs = []
        start = None
        for i, f in enumerate(flags):
            if not f and start is None:
                start = i
            elif f and start is not None:
                runs.append((start, i - 1))
                start = None
        if start is not None:
            runs.append((start, len(flags) - 1))
        return runs

    @staticmethod
    def _build_fragment_points(dense, a, b, original, knots):
        """把被切分保留段（密集区间 [a,b]）还原成稀疏点：切边界点 + 区间内原始控制点。

        **不要整段保留密集点**：否则每次擦除都再次密集化，点数指数爆炸。
        """
        n = len(original)
        nk = len(knots)
        a = max(0, min(int(a), nk - 1))
        b = max(a, min(int(b), nk - 1))
        # 起点：切边界恰为原始控制点就用它（保证稀疏），否则用插值点并回退到左侧控制点。
        ka = knots[a]
        if ka >= 0:
            pts = [original[ka]]
        else:
            pts = [dense[a]]
            j = a - 1
            while j >= 0 and knots[j] < 0:
                j -= 1
            ka = knots[j] if j >= 0 else -1
        kb = knots[b]
        if kb >= 0:
            end_pt = original[kb]
            interior_end = kb
        else:
            end_pt = dense[b]
            j = b + 1
            while j < nk and knots[j] < 0:
                j += 1
            interior_end = knots[j] if j < nk else n
        for k in range(ka + 1, interior_end):
            if 0 <= k < n:
                pts.append(original[k])
        if pts[-1] != end_pt:
            pts.append(end_pt)
        # 防御：异常超长原始笔划降采样（正常情况不会触发）
        if len(pts) > 600:
            keep = pts[::3]
            if keep[-1] != pts[-1]:
                keep.append(pts[-1])
            pts = keep
        return pts

    def _apply_eraser(self, eraser):
        return self._apply_erasers([eraser] if eraser else [])

    def _apply_erasers(self, erasers):
        """多橡皮路径一次性擦除全部 pen 笔划，返回 erase 撤销 dict（未擦到返回 None）。
        多指合并时一次重建、只压一条撤销；先包围盒剔除，再用 ribbon 的 contains 判定。
        """
        cores = []      # [(width, radius, points)]
        for e in (erasers or []):
            pts = e.get("points") or []
            if not pts:
                continue
            w = float(e.get("width", 32.0))
            cores.append((w, max(w / 2.0, 1.0), pts))
        if not cores:
            return None
        # 用最大半径：细分更细更稳，只多几个采样点
        radius = max(c[1] for c in cores)
        xs = [p[0] for _w, _r, pts in cores for p in pts]
        ys = [p[1] for _w, _r, pts in cores for p in pts]
        # 橡皮包围盒（外扩 radius，用于整笔快速剔除）
        er_bbox = [min(xs) - radius, min(ys) - radius,
                   max(xs) - min(xs) + 2 * radius, max(ys) - min(ys) + 2 * radius]
        _dots = []          # [(x, y, radius)] 单点/点擦
        _ribbons = []       # [(width, QPainterPath)] 多段擦除的中心线
        for _w, _r, pts in cores:
            pxs = [p[0] for p in pts]
            pys = [p[1] for p in pts]
            if len(pts) == 1 or (max(pxs) - min(pxs) < 0.01
                                 and max(pys) - min(pys) < 0.01):
                _dots.append((pts[0][0], pts[0][1], _r))
                continue
            center = QPainterPath()
            center.moveTo(pts[0][0], pts[0][1])
            for p in pts[1:]:
                center.lineTo(p[0], p[1])
            _ribbons.append((_w, center))
        _ribbon_cache = {}

        def hits_core(p, margin):
            # margin=墨迹半宽：中心点落在 radius+margin 内即被擦到
            px, py = p[0], p[1]
            for dx0, dy0, r in _dots:
                dx = px - dx0
                dy = py - dy0
                rr = r + margin
                if dx * dx + dy * dy <= rr * rr:
                    return True
            for ri, (w, center) in enumerate(_ribbons):
                key = (ri, w, margin)
                rb = _ribbon_cache.get(key)
                if rb is None:
                    stk = QPainterPathStroker()
                    stk.setWidth(w + 2.0 * margin)
                    stk.setCapStyle(Qt.PenCapStyle.RoundCap)
                    stk.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    rb = stk.createStroke(center)
                    _ribbon_cache[key] = rb
                if rb.contains(QPointF(px, py)):
                    return True
            return False

        removed = []   # 按原顺序（index=重建列表位置）
        fragments = []     # [(index_in_new_list, frag_dict)]
        new_list = []
        broken_grps = set()   # 被切分的分组 id（要清 grp）
        for s in self._strokes:
            if s.get("op") != "pen":
                # 旧蒙层橡皮：保留以向后兼容，不参与路径修改
                new_list.append(s)
                continue
            bb = self._stroke_bbox(s)
            # 包围盒不相交 → 整笔跳过
            if not bb or bb[0] > er_bbox[0] + er_bbox[2] or bb[0] + bb[2] < er_bbox[0] \
                    or bb[1] > er_bbox[1] + er_bbox[3] or bb[1] + bb[3] < er_bbox[1]:
                new_list.append(s)
                continue
            # 子段须 ≤ 半径一半，否则直线中段会被整段漏擦
            dense, knots = self._stroke_dense_track(
                s, max_gap=max(4.0, radius * 0.5))
            if not dense:
                new_list.append(s)
                continue
            # 中心点落在 radius+半宽内即墨被擦，缺口≈橡皮直径
            _margin = max(0.5, float(s.get("width", 4.0)) / 2.0)

            def hits(p, _m=_margin):
                return hits_core(p, _m)

            flags = [hits(p) for p in dense]
            if not any(flags):
                new_list.append(s)
                continue
            orig_pts = s.get("points") or []
            fig_k = _figure_of(s)
            # 图形碎片只用轮廓点列；knots 索引须对应同一份点列
            ink_pts = _fig_ink_pts(fig_k, orig_pts)
            # 碎片继承 pat，虚线/箭头相位才能接回原位
            pat_ref = None
            if _is_pattern_style(s.get("style")) and len(ink_pts) >= 2:
                pat_ref = s.get("pat")
                if not pat_ref:
                    pat_ref = [float(ink_pts[0][0]), float(ink_pts[0][1]),
                               float(ink_pts[-1][0]), float(ink_pts[-1][1])]
            old_snap = _snap_stroke(s)
            if s.get("grp"):
                # 立体图形被切分 → 拆组；同组其它笔划也要清 grp
                broken_grps.add(str(s["grp"]))
            removed.append({
                "index": len(new_list),
                "id": int(s.get("id", 0)),
                "old": old_snap})
            runs = self._split_runs(flags)
            # 闭合轮廓首末段几何连通，_split_runs 会多切一刀 → 合成一段。
            # 不能循环旋转数组：会破坏控制点索引单调递增，碎片退化成直线。
            merge_wrap = (fig_k and len(ink_pts) >= 3
                          and _same_pt(ink_pts[0], ink_pts[-1]) and len(runs) >= 2
                          and runs[0][0] == 0 and runs[-1][1] == len(flags) - 1)

            def _cut_pt(keep, inside):
                """在 keep→inside 上二分求橡皮边界交点。
                用未命中采样点直接切口会让缺口随采样步长抖动。
                """
                lo, hi = 0.0, 1.0          # t=0 → keep（未命中），t=1 → inside（命中）
                for _ in range(18):
                    mid = 0.5 * (lo + hi)
                    if hits((keep[0] + (inside[0] - keep[0]) * mid,
                             keep[1] + (inside[1] - keep[1]) * mid)):
                        hi = mid
                    else:
                        lo = mid
                t = 0.5 * (lo + hi)
                out = [keep[0] + (inside[0] - keep[0]) * t,
                       keep[1] + (inside[1] - keep[1]) * t]
                if len(keep) > 2:   # 保留附加维度（元数一致）
                    out.extend(list(keep[2:]))
                return out

            frag_pts_list = []
            n_dense = len(dense)
            for a, b in runs:
                fp = self._build_fragment_points(dense, a, b, ink_pts, knots)
                if fp:
                    # 切口两端精确落到橡皮边界
                    if a > 0 and a < n_dense:
                        fp[0] = _cut_pt(dense[a], dense[a - 1])
                    if 0 <= b < n_dense - 1:
                        fp[-1] = _cut_pt(dense[b], dense[b + 1])
                frag_pts_list.append(fp)
            if merge_wrap:
                tail = list(frag_pts_list[-1])
                skip = tail[-1]
                head = [p for p in frag_pts_list[0]
                        if abs(p[0] - skip[0]) > 1e-6 or abs(p[1] - skip[1]) > 1e-6]
                frag_pts_list = frag_pts_list[1:-1] + [tail + head]
            for frag_pts in frag_pts_list:
                # 单点残段也保留（渲染成圆点）
                if not frag_pts:
                    continue
                frag = {"op": "pen", "color": s.get("color", ""),
                        "width": float(s.get("width", 4.0)),
                        "style": s.get("style", ""),
                        "points": frag_pts}
                if pat_ref:
                    frag["pat"] = [float(v) for v in pat_ref]
                fragments.append((len(new_list), frag))
                new_list.append(frag)
        if not removed:
            return None
        # 落盘：删原行、插碎片、重排序号
        added_ids = []
        if self._store:
            for r in removed:
                self._store.delete_stroke(r["id"])
            for _, frag in fragments:
                sid = self._store.add_stroke(frag["op"], frag["color"],
                                             frag["width"], frag["points"],
                                             frag.get("style", ""),
                                             pat=frag.get("pat"))
                if sid is not None:
                    frag["id"] = int(sid)
                    added_ids.append(int(sid))
        else:
            # 无存储时用大基数临时 id 防冲突
            base = 1000000
            for i, (_, frag) in enumerate(fragments):
                frag["id"] = base + i
                added_ids.append(base + i)
        self._strokes = new_list
        if broken_grps:
            for st in self._strokes:
                if str(st.get("grp") or "") in broken_grps:
                    _set_grp(st, "")
                    if self._store and st.get("id") is not None:
                        self._store.update_stroke(
                            int(st["id"]), st.get("op", "pen"), st.get("color", ""),
                            float(st.get("width", 4.0)), st.get("points") or [],
                            grp="")
        self._sel_grid = None   # 圈选索引失效
        self._plain = None   # 无选中版失效
        if self._store:
            self._store.set_all_seq([s["id"] for s in self._strokes])
        # 旧选择可能引用已删/已切笔划
        self._sel_poly = None
        self._selection = []
        self._sel_rect = None
        self._sel_active = False
        self._sel_color = ""
        self._sel_width = 0
        self._render_all()
        self._bump()
        self.selectionChanged.emit()
        self._bump_thumbs()   # 擦除 → 缩略图刷新
        return {"type": "erase", "removed": removed, "added_ids": added_ids}

    # ---------- 选择：内部 ----------
    def _select_ids(self, ids):
        """设置选中集合，只重绘选中描边层；集合未变则跳过。"""
        new_ids = list(ids)
        if (new_ids == self._selection and self._plain is not None
                and not self._plain.isNull()):
            return
        self._selection = new_ids
        self._preview_base = None   # 选择变化 → 预览底图失效
        self._update_selection_style()
        self._render_selection_overlay()
        self._bump()
        self.selectionChanged.emit()

    def _update_selection_style(self):
        colors = set()
        widths = set()
        for s in self._strokes:
            if s.get("id") in self._selection:
                colors.add((s.get("color") or "") or "mono")
                widths.add(float(s.get("width", 4.0)))
        self._sel_color = colors.pop() if len(colors) == 1 else ""
        self._sel_width = float(widths.pop()) if len(widths) == 1 else 0.0

    def _compute_selection_rect(self, reset_rot=True):
        if reset_rot:
            self._sel_rot_deg = 0.0   # 新直框 → 旋转姿态归零
        if not self._selection:
            self._sel_rect = None
            self._sel_active = False
            return
        xs = []
        ys = []
        for s in self._strokes:
            if s.get("id") not in self._selection:
                continue
            pad = max(float(s.get("width", 4.0)) / 2.0, _shape_extent(s))
            bb = self._stroke_bbox(s, pad)
            if bb:
                xs.extend([bb[0], bb[0] + bb[2]])
                ys.extend([bb[1], bb[1] + bb[3]])
        if not xs:
            self._sel_rect = None
            self._sel_active = False
            return
        minx, miny = min(xs), min(ys)
        maxx, maxy = max(xs), max(ys)
        self._sel_rect = [minx, miny, maxx - minx, maxy - miny]
        self._sel_active = True

    def _build_sel_grid(self):
        """笔划包围盒的均匀网格索引，圈选时只遍历覆盖到的格。
        圈选区域碰到笔划 ⇒ 包围盒必相交 ⇒ 必在覆盖格中，剪枝安全。
        """
        grid = {}
        for s in self._strokes:
            if s.get("op") != "pen":
                continue
            bb = self._stroke_bbox(s, _shape_extent(s))
            if bb is None:
                continue
            c0x = int(bb[0] // _SEL_GRID_CELL)
            c1x = int((bb[0] + bb[2]) // _SEL_GRID_CELL)
            c0y = int(bb[1] // _SEL_GRID_CELL)
            c1y = int((bb[1] + bb[3]) // _SEL_GRID_CELL)
            for cx in range(c0x, c1x + 1):
                for cy in range(c0y, c1y + 1):
                    grid.setdefault((cx, cy), []).append(s)
        return grid

    def _grid_candidates(self, grid, pb):
        """圈选包围盒覆盖格内的去重候选笔划（候选集 ⊇ 真实相触）。"""
        c0x = int(pb.left() // _SEL_GRID_CELL)
        c1x = int(pb.right() // _SEL_GRID_CELL)
        c0y = int(pb.top() // _SEL_GRID_CELL)
        c1y = int(pb.bottom() // _SEL_GRID_CELL)
        seen = set()
        out = []
        for cx in range(c0x, c1x + 1):
            for cy in range(c0y, c1y + 1):
                for s in grid.get((cx, cy), ()):
                    if id(s) not in seen:
                        seen.add(id(s))
                        out.append(s)
        return out

    def _stroke_ink_path(self, stroke):
        """笔划墨迹填充路径（圈选相触判定用）。
        优先复用渲染缓存 _outline，缺失时按中心线描成实心 ribbon 并缓存。
        """
        out = stroke.get("_outline")
        if out is not None:
            return out
        cached = stroke.get("_ink_path")
        if cached is not None:
            return cached
        pts = stroke.get("points") or []
        width = float(stroke.get("width", 4.0))
        if not pts or width <= 0:
            return None
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        is_dot = len(pts) == 1 or (max(xs) - min(xs) < 0.01 and max(ys) - min(ys) < 0.01)
        try:
            if is_dot:
                r = max(0.5, width / 2.0)
                path = QPainterPath()
                path.addEllipse(QPointF(pts[0][0], pts[0][1]), r, r)
                path.setFillRule(Qt.WindingFill)
            else:
                center = _polyline_path(_fig_ink_pts(_figure_of(stroke), pts)) \
                    if _is_shape_stroke(stroke) \
                    else _stroke_path(pts, width)
                stroker = QPainterPathStroker()
                # 形状线按视觉半宽加宽，否则波浪峰谷/双线外侧选不中
                stroker.setWidth(max(1.0, width, 2.0 * _shape_extent(stroke)))
                stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
                stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                path = stroker.createStroke(center)
                if path.isEmpty():
                    return None
                path.setFillRule(Qt.WindingFill)
            stroke["_ink_path"] = path
            return path
        except Exception:
            return None

    def _select_inside_polygon(self):
        """圈选（相触即选）：圈选区域碰到笔迹墨迹任一部分即选中该笔划。
        先用网格索引取候选，再用墨迹路径 intersects 精确判定。
        """
        poly_pts = self._sel_poly or []
        if len(poly_pts) < 3:
            self._select_ids([])
            return
        # WindingFill+simplified：自交圈按并集算区域
        lpath = QPainterPath()
        lpath.setFillRule(Qt.WindingFill)
        lpath.moveTo(poly_pts[0][0], poly_pts[0][1])
        for p in poly_pts[1:]:
            lpath.lineTo(p[0], p[1])
        lpath.closeSubpath()
        try:
            lpath = lpath.simplified()
        except Exception:
            pass
        pb = lpath.boundingRect()
        grid = self._sel_grid
        if grid is None:
            grid = self._build_sel_grid()
            self._sel_grid = grid
        sel = []
        for s in self._grid_candidates(grid, pb):
            ip = self._stroke_ink_path(s)
            if ip is not None and ip.intersects(lpath):
                sel.append(s.get("id"))
        # 立体图形多笔成组：碰到任一笔即整组选中（单击同理）。
        self._select_ids(self._expand_grp(sel))

    def _expand_grp(self, ids):
        """按 grp 把选中 id 扩成全组。
        立体图形单击/圈选任一边即选整个图形；被橡皮切过的 grp 已清空，不扩张。
        """
        have = {i for i in (ids or []) if i is not None}
        groups = {str(s["grp"]) for s in self._strokes
                  if s.get("id") in have and s.get("grp")}
        if not groups:
            return [i for i in (ids or []) if i is not None]
        out = [i for i in (ids or []) if i is not None]
        seen = set(out)
        for s in self._strokes:
            sid = s.get("id")
            if str(s.get("grp") or "") in groups and sid not in seen:
                seen.add(sid)
                out.append(sid)
        return out

    def _hit_stroke(self, x, y):
        """返回命中点最近的 pen 笔划 id（距中心线 ≤ 半宽+3px），否则 None。
        按线段距离而非采样点：自适应细分后直线段可能只有两个端点。
        """
        best = None
        best_d2 = float('inf')
        for s in self._strokes:
            if s.get("op") != "pen":
                continue
            # 半宽（形状线取视觉半宽）+3px
            tol = max(float(s.get("width", 4.0)) / 2.0, _shape_extent(s)) + 3.0
            tol2 = tol * tol
            dense = self._stroke_dense_points(s)
            if not dense:
                continue
            if len(dense) == 1:
                d2 = (dense[0][0] - x) ** 2 + (dense[0][1] - y) ** 2
                if d2 <= tol2 and d2 < best_d2:
                    best_d2 = d2
                    best = s.get("id")
                continue
            for i in range(len(dense) - 1):
                ax, ay = dense[i]
                bx, by = dense[i + 1]
                vx = bx - ax
                vy = by - ay
                L2 = vx * vx + vy * vy
                if L2 < 1e-12:
                    d2 = (x - ax) ** 2 + (y - ay) ** 2
                else:
                    t = ((x - ax) * vx + (y - ay) * vy) / L2
                    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
                    ex = ax + t * vx
                    ey = ay + t * vy
                    d2 = (x - ex) ** 2 + (y - ey) ** 2
                if d2 <= tol2 and d2 < best_d2:
                    best_d2 = d2
                    best = s.get("id")
        return best

    @staticmethod
    def _point_in_rect(x, y, r):
        return bool(r) and r[0] <= x <= r[0] + r[2] and r[1] <= y <= r[1] + r[3]

    # ---------- 选择：QML 槽 ----------
    def _set_lasso(self, points):
        """圈选原始视口点 → 画布坐标并平滑；平滑路径同时用于命中判定与 QML 虚线
        （判定与显示必须是同一条曲线）。
        """
        raw = self._v2c_poly(points)
        smooth, applied = _smooth_closed_path(raw)
        self._sel_poly_raw = raw
        self._sel_poly = smooth if applied else raw
        self._sel_path = smooth if applied else raw

    @Property('QVariantList', notify=lassoPathChanged)
    def selectionLassoPath(self):
        """圈选中的平滑闭合路径（视口坐标），供 QML 画虚线+填充。"""
        if self._sel_poly is None:
            return []
        return self._c2v_pairs(self._sel_path or self._sel_poly)

    @Slot('QVariantList')
    def beginSelection(self, points):
        self._sel_active = False
        self._sel_rect = None
        self._set_lasso(points)
        self.lassoPathChanged.emit()
        self._select_inside_polygon()

    @Slot('QVariantList')
    def updateSelection(self, points):
        self._set_lasso(points)
        self.lassoPathChanged.emit()
        self._select_inside_polygon()

    @Slot()
    def endSelection(self):
        self._sel_poly = None
        self._sel_poly_raw = None
        self._sel_path = None
        self.lassoPathChanged.emit()
        self._compute_selection_rect()
        self._update_selection_style()
        self._render_selection_overlay()
        self._bump()
        self.selectionChanged.emit()

    @Slot()
    def cancelSelection(self):
        self._sel_poly = None
        self._sel_poly_raw = None
        self._sel_path = None
        self.lassoPathChanged.emit()
        self._selection = []
        self._sel_rect = None
        self._sel_active = False
        self._sel_color = ""
        self._sel_width = 0
        self._render_selection_overlay()
        self._bump()
        self.selectionChanged.emit()

    @Slot(float, float)
    def clickSelect(self, x, y):
        """单击选择：命中则选中（有 grp 的整组一起选）；矩形内点空白保持选择。"""
        x, y = self._v2c(x, y)   # 视口 → 画布
        hit = self._hit_stroke(x, y)
        if hit is not None:
            self._selection = self._expand_grp([hit])
            self._sel_poly = None
            self._compute_selection_rect()
            self._update_selection_style()
            self._render_selection_overlay()
            self._bump()
            self.selectionChanged.emit()
        elif self._sel_active and self._point_in_rect(x, y, self._sel_rect):
            pass  # 在选中矩形内点空白 → 保持选择
        else:
            self.clearSelection()

    @Slot()
    def clearSelection(self):
        self._sel_poly = None
        self._sel_poly_raw = None
        self._sel_path = None
        self.lassoPathChanged.emit()
        self._selection = []
        self._sel_rect = None
        self._sel_active = False
        self._sel_color = ""
        self._sel_width = 0
        self._render_selection_overlay()
        self._bump()
        self.selectionChanged.emit()

    @Slot(float, float, float, float)
    def applyTransform(self, x1, y1, w1, h1):
        """把选中笔划映射到目标矩形（视口坐标 → 画布）。"""
        cx, cy = self._v2c(x1, y1)
        s = self._view_s if self._view_s > 0 else 1.0
        self._apply_transform(cx, cy, float(w1) / s, float(h1) / s)

    def _apply_transform(self, x1, y1, w1, h1):
        """把选中笔划映射到目标矩形（平移或等比缩放）。
        拖拽中只记预览、endModify 一次性提交；无拖拽上下文时逐事件直接映射。
        """
        r = self._sel_rect
        if not r or not self._selection:
            return
        # 以基准矩形映射，避免逐事件累积
        if self._modify_snapshot is not None and self._modify_base_rect is not None:
            x0, y0, w0, h0 = self._modify_base_rect
            if w0 <= 0 or h0 <= 0:
                return
            new_preview = (w1 / w0, h1 / h0, x1 - x0, y1 - y0)
            new_rect = [x1, y1, w1, h1]
            if new_preview == self._modify_preview and new_rect == self._sel_rect:
                return
            self._modify_preview = new_preview
            self._sel_rect = new_rect
            self._sel_active = True
            self._render_modify_preview()
            self._bump()
            self.selectionChanged.emit()
            return
        # 无拖拽上下文兜底：直接逐事件映射向量数据
        x0, y0, w0, h0 = r
        if w0 <= 0 or h0 <= 0:
            return
        for s in self._strokes:
            if s.get("id") not in self._selection or s.get("op") != "pen":
                continue
            new_pts = []
            for pt in s.get("points", []):
                px, py = pt[0], pt[1]
                if len(pt) > 2:
                    new_pts.append([x1 + (px - x0) * (w1 / w0),
                                    y1 + (py - y0) * (h1 / h0), pt[2]])
                else:
                    new_pts.append([x1 + (px - x0) * (w1 / w0),
                                    y1 + (py - y0) * (h1 / h0)])
            s["points"] = new_pts
            # pat 一起映射，否则缩放后虚线/箭头错位
            _pat_new = _map_pat(s, lambda px, py: (x1 + (px - x0) * (w1 / w0),
                                                  y1 + (py - y0) * (h1 / h0)))
            _set_pat(s, _pat_new)
            self._invalidate_stroke_cache(s)   # 几何变化 → 失效派生缓存
            if self._store:
                self._store.update_stroke(s["id"], s.get("op"), s.get("color", ""),
                                          s.get("width", 4.0), s["points"],
                                          pat=_pat_new)
        self._sel_grid = None
        self._plain = None
        self._sel_rect = [x1, y1, w1, h1]
        self._sel_active = True
        self._update_selection_style()
        self._render_all()
        self._bump()
        self.selectionChanged.emit()
        self._bump_thumbs()

    @Slot()
    def beginModify(self):
        self._modify_snapshot = []
        self._modify_base_rect = list(self._sel_rect) if self._sel_rect else None
        self._modify_preview = None
        self._preview_base = None   # 新一次拖拽 → 重建预览底图
        for s in self._strokes:
            if s.get("id") in self._selection:
                self._modify_snapshot.append({"id": s["id"], "old": _snap_stroke(s)})

    def _modify_map_pt(self, px, py):
        """把一点按当前拖拽预览映射到屏幕坐标（含选中框旋转姿态）。
        旋转态 W = R_c2(θ)∘X∘R_c1(θ)⁻¹，须与 _render_modify_preview 的变换逐字一致。
        """
        sx, sy, dx, dy = self._modify_preview
        x0, y0, w0, h0 = self._modify_base_rect
        qx = x0 + dx + (px - x0) * sx
        qy = y0 + dy + (py - y0) * sy
        deg = float(self._sel_rot_deg or 0.0)
        if abs(deg) < 0.01:
            return qx, qy
        th = math.radians(deg)
        cc, ss = math.cos(th), math.sin(th)
        c1x, c1y = x0 + w0 / 2.0, y0 + h0 / 2.0
        ax_, ay_ = px - c1x, py - c1y
        bx_ = c1x + ax_ * cc + ay_ * ss
        by_ = c1y - ax_ * ss + ay_ * cc
        qx = x0 + dx + (bx_ - x0) * sx
        qy = y0 + dy + (by_ - y0) * sy
        c2x = x0 + dx + (c1x - x0) * sx
        c2y = y0 + dy + (c1y - y0) * sy
        ex_, ey_ = qx - c2x, qy - c2y
        return c2x + ex_ * cc - ey_ * ss, c2y + ex_ * ss + ey_ * cc

    def _commit_modify_preview(self):
        """把拖拽预览的变换一次性应用到选中笔划向量与存储。"""
        sx, sy, dx, dy = self._modify_preview
        x0, y0, w0, h0 = self._modify_base_rect
        # 纯平移走图层平移快速路径（免重烘焙），见 _shift_stroke_layers。
        if sx == 1.0 and sy == 1.0:
            sel_strokes = [s for s in self._strokes
                           if s.get("id") in self._selection
                           and s.get("op") == "pen"]
            if self._shift_stroke_layers(sel_strokes, dx, dy):
                for s in sel_strokes:
                    new_pts = []
                    for pt in s.get("points", []):
                        rp = [pt[0] + dx, pt[1] + dy]
                        if len(pt) > 2:
                            rp.append(pt[2])
                        new_pts.append(rp)
                    s["points"] = new_pts
                    _pat_new = _map_pat(s, lambda px, py: (px + dx, py + dy))
                    _set_pat(s, _pat_new)
                    if self._store:
                        self._store.update_stroke(
                            s["id"], s.get("op"), s.get("color", ""),
                            s.get("width", 4.0), new_pts, pat=_pat_new)
                self._sel_grid = None
                self._plain = None
                self._bump_thumbs()
                return
        for s in self._strokes:
            if s.get("id") not in self._selection or s.get("op") != "pen":
                continue
            new_pts = []
            for pt in s.get("points", []):
                nx, ny = self._modify_map_pt(pt[0], pt[1])
                if len(pt) > 2:
                    new_pts.append([nx, ny, pt[2]])
                else:
                    new_pts.append([nx, ny])
            s["points"] = new_pts
            _pat_new = _map_pat(s, self._modify_map_pt)
            _set_pat(s, _pat_new)
            self._invalidate_stroke_cache(s)
            if self._store:
                self._store.update_stroke(s["id"], s.get("op"), s.get("color", ""),
                                          s.get("width", 4.0), s["points"],
                                          pat=_pat_new)
        self._sel_grid = None
        self._plain = None
        self._bump_thumbs()

    @Slot()
    def endModify(self):
        """结束组合修改：有实际变换则提交并压一次 modify 撤销。"""
        if not self._modify_snapshot:
            return
        changes = []
        if (self._modify_preview is not None and len(self._modify_preview) == 4
                and self._modify_preview[0] != "rot"):
            sx, sy, dx, dy = self._modify_preview
            if sx != 1.0 or sy != 1.0 or abs(dx) > 0.01 or abs(dy) > 0.01:
                self._commit_modify_preview()
                for item in self._modify_snapshot:
                    changes.append({"id": item["id"], "old": item["old"]})
                self._render_all()
                self._bump()
        else:
            # 无拖拽上下文（旧路径）：直接比较数据
            for item in self._modify_snapshot:
                sid = item["id"]
                old = item["old"]
                for s in self._strokes:
                    if s.get("id") == sid:
                        new = _snap_stroke(s)
                        if new != old:
                            changes.append({"id": sid, "old": old})
                        break
        self._modify_preview = None
        self._modify_base_rect = None
        self._modify_snapshot = None
        self._preview_base = None
        if changes:
            self._push_undo({"type": "modify", "changes": changes})

    # ---------- 选择：旋转（绕选中矩形中心） ----------
    def _render_rotate_preview(self):
        """旋转拖拽预览：以预览底图为底，绕选中矩形中心旋转合入选中笔迹。
        选中少走矢量（锐利）、多走图层位图（快），松手提交时重绘为矢量。
        """
        if self._plain is None or self._plain.isNull():
            self._render_all()
            return
        if not self._rot_center or not self._rot_angle:
            self._render_selection_overlay()
            return
        cx, cy = self._rot_center
        deg = float(self._rot_angle)
        base = self._preview_base
        if base is None or base.isNull():
            base = self._build_preview_base()
        img = base.copy()
        sel = set(self._selection or [])
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        self._apply_view(p)
        p.save()
        p.translate(cx, cy)
        p.rotate(deg)
        p.translate(-cx, -cy)
        if self._preview_use_vector():
            for s in self._strokes:
                if s.get("id") in sel and s.get("op") == "pen":
                    _draw_selection_outline(p, s, self._light)
                    _draw_stroke(p, s, self._light)
        else:
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            for s in self._strokes:
                if s.get("id") in sel and s.get("op") == "pen":
                    self._blit_stroke(p, s, True)
        p.restore()
        p.end()
        self._image = img

    @Slot()
    def beginRotate(self):
        if not self._selection or not self._sel_rect:
            return
        r = self._sel_rect
        self._rot_center = (r[0] + r[2] / 2.0, r[1] + r[3] / 2.0)
        self._rot_angle = 0.0
        self.beginModify()

    @Slot(float)
    def rotatePreview(self, deg):
        try:
            d = float(deg)
            if self._rot_center is None or d == self._rot_angle:
                return
            self._rot_angle = d
            self._render_rotate_preview()
            self._bump()
        except Exception as e:
            plugin_logger.debug(f"旋转预览失败: {e}")

    @Slot()
    def endRotate(self):
        """结束旋转：按角度旋转选中笔迹并落盘，压一次 modify 撤销。
        角度并入 _sel_rot_deg，框保持旋转姿态直到重选。
        """
        try:
            if self._modify_snapshot is None:
                self._rot_center = None
                self._rot_angle = 0.0
                return
            ang = float(self._rot_angle or 0.0)
            if abs(ang) > 0.01 and self._rot_center:
                cx, cy = self._rot_center
                rad = math.radians(ang)
                c, s = math.cos(rad), math.sin(rad)
                sel = set(self._selection or [])
                for st in self._strokes:
                    if st.get("id") not in sel or st.get("op") != "pen":
                        continue
                    new_pts = []
                    for pt in st.get("points", []):
                        dx, dy = pt[0] - cx, pt[1] - cy
                        rp = [cx + dx * c - dy * s, cy + dx * s + dy * c]
                        if len(pt) > 2:
                            rp.append(pt[2])
                        new_pts.append(rp)
                    st["points"] = new_pts
                    # pat 一起旋转，否则虚线/箭头错位
                    _pat_new = _map_pat(st, lambda px, py: (
                        cx + (px - cx) * c - (py - cy) * s,
                        cy + (px - cx) * s + (py - cy) * c))
                    _set_pat(st, _pat_new)
                    self._invalidate_stroke_cache(st)
                    if self._store:
                        self._store.update_stroke(st["id"], st.get("op"),
                                                  st.get("color", ""),
                                                  st.get("width", 4.0), st["points"],
                                                  pat=_pat_new)
                self._sel_grid = None
                self._plain = None
                changes = [{"id": item["id"], "old": item["old"]}
                           for item in self._modify_snapshot]
                self._sel_rot_deg += ang   # 并入当前选择姿态，框不重包围
                self._render_all()
                self._bump()
                if changes:
                    self._push_undo({"type": "modify", "changes": changes})
                self._bump_thumbs()
            self._rot_center = None
            self._rot_angle = 0.0
            self._modify_preview = None
            self._modify_base_rect = None
            self._modify_snapshot = None
            self._preview_base = None
            # 不重算选中矩形：框按 _sel_rot_deg 旋转，重选时才归零重包围
            self._update_selection_style()
            self.selectionChanged.emit()
        except Exception as e:
            plugin_logger.debug(f"提交旋转失败: {e}")

    @Slot(str)
    def beginRotatedScale(self, corner):
        try:
            if not self._selection or not self._sel_rect:
                return
            r = self._sel_rect
            if r[2] <= 0 or r[3] <= 0:
                return
            self._rscale = {
                "corner": corner,
                "rect0": list(r),
                "cx": r[0] + r[2] / 2.0,
                "cy": r[1] + r[3] / 2.0,
                "theta": float(self._sel_rot_deg or 0.0),
                "strokes": [(s, [list(p) for p in (s.get("points") or [])])
                             for s in self._strokes
                             if s.get("id") in self._selection and s.get("op") == "pen"],
            }
            self.beginModify()
        except Exception as e:
            plugin_logger.debug(f"开始旋转态缩放失败: {e}")

    def _scale_aspect_snap(self, mx, my, corner, x0, y0, w0, h0, theta=None):
        """等比例缩放吸附 → (px, py, guide)；未吸附时 guide 为 None。
        吸附线过锚角、方向为"拖角−锚角"向量（随姿态旋转），超过 _ASPECT_SNAP_PX 不吸附。
        """
        if w0 <= 1e-6 or h0 <= 1e-6:
            return mx, my, None
        if corner == "tl":
            ax, ay, sx, sy = x0 + w0, y0 + h0, -1.0, -1.0
        elif corner == "tr":
            ax, ay, sx, sy = x0, y0 + h0, 1.0, -1.0
        elif corner == "br":
            ax, ay, sx, sy = x0, y0, 1.0, 1.0
        else:                                   # bl
            ax, ay, sx, sy = x0 + w0, y0, -1.0, 1.0
        deg = float(self._sel_rot_deg or 0.0) if theta is None else float(theta)
        th = math.radians(deg)
        cc, ss = math.cos(th), math.sin(th)
        cx, cy = x0 + w0 / 2.0, y0 + h0 / 2.0
        vax = cx + (ax - cx) * cc - (ay - cy) * ss
        vay = cy + (ax - cx) * ss + (ay - cy) * cc
        bxv, byv = sx * w0, sy * h0
        vdx = bxv * cc - byv * ss
        vdy = bxv * ss + byv * cc
        ln = math.hypot(vdx, vdy)
        if ln < 1e-6:
            return mx, my, None
        ux, uy = vdx / ln, vdy / ln
        t = (mx - vax) * ux + (my - vay) * uy
        if abs(t) < 6.0:
            return mx, my, None   # 离锚角太近不吸附（否则一拖就跳）
        if t < 0.0:
            ux, uy, t = -ux, -uy, -t
        px, py = vax + ux * t, vay + uy * t
        if math.hypot(mx - px, my - py) > _ASPECT_SNAP_PX:
            return mx, my, None
        return px, py, [vax, vay,
                        vax + ux * (t + _ASPECT_GUIDE_EXT),
                        vay + uy * (t + _ASPECT_GUIDE_EXT)]

    def _set_scale_aspect_guide(self, guide):
        g = [float(v) for v in guide] if guide else []
        if g != self._scale_aspect_guide:
            self._scale_aspect_guide = g
            # 只发通知不动 imageVersion → QML 只重画引导线
            self.imageVersionChanged.emit()

    @Slot(float, float, str, float, float, float, float, result="QVariantList")
    def snapScaleAspect(self, mx, my, corner, x0, y0, w0, h0):
        s = self._view_s if self._view_s > 0 else 1.0
        cx, cy = self._v2c(mx, my)
        try:
            px, py, guide = self._scale_aspect_snap(cx, cy, str(corner),
                                                    float(x0), float(y0),
                                                    float(w0) / s, float(h0) / s)
        except Exception as e:
            plugin_logger.debug(f"等比例缩放吸附失败: {e}")
            px, py, guide = cx, cy, None
        self._set_scale_aspect_guide(guide)
        vx, vy = self._c2v(px, py)          # 画布 → 视口（QML 拿它定位鼠标）
        return [vx, vy]

    @Slot()
    def clearScaleAspectGuide(self):
        self._set_scale_aspect_guide(None)

    @Slot(float, float)
    def rotatedScaleTo(self, mx, my):
        """旋转态缩放：保持旋转姿态，锚角（对角）屏幕位置不动、拖角跟随鼠标。
        在旋转参考系里量出新长宽，新框中心取两视觉对角中点；先做等比吸附。
        """
        try:
            rs = self._rscale
            if not rs or not rs["strokes"]:
                return
            corner = rs["corner"]
            x0, y0, w0, h0 = rs["rect0"]
            mx, my, guide = self._scale_aspect_snap(float(mx), float(my), corner,
                                                    float(x0), float(y0),
                                                    float(w0), float(h0),
                                                    rs["theta"])
            self._set_scale_aspect_guide(guide)
            cx, cy = rs["cx"], rs["cy"]
            th = math.radians(rs["theta"])
            cc, ss = math.cos(th), math.sin(th)
            if corner == "tl":
                ax, ay = x0 + w0, y0 + h0
            elif corner == "tr":
                ax, ay = x0, y0 + h0
            elif corner == "br":
                ax, ay = x0, y0
            else:  # bl
                ax, ay = x0 + w0, y0
            vax = cx + (ax - cx) * cc - (ay - cy) * ss
            vay = cy + (ax - cx) * ss + (ay - cy) * cc
            ddx, ddy = float(mx) - vax, float(my) - vay
            ux = ddx * cc + ddy * ss
            uy = -ddx * ss + ddy * cc
            minSize = 8.0
            nw = max(abs(ux), minSize)
            nh = max(abs(uy), minSize)
            ncx = (vax + float(mx)) / 2.0
            ncy = (vay + float(my)) / 2.0
            nl = ncx - nw / 2.0
            nt = ncy - nh / 2.0
            self._apply_transform(nl, nt, nw, nh)
        except Exception as e:
            plugin_logger.debug(f"旋转态缩放失败: {e}")

    @Slot()
    def endRotatedScale(self):
        """结束旋转态缩放：按与预览一致的映射提交并压一次 modify 撤销。"""
        try:
            if self._rscale is None:
                return
            rs = self._rscale
            pv = self._modify_preview
            self._rscale = None
            changes = [{"id": item["id"], "old": item["old"]}
                       for item in (self._modify_snapshot or [])]
            if (isinstance(pv, tuple) and len(pv) == 4 and pv[0] != "rot"):
                for (stroke, start_pts) in rs["strokes"]:
                    new_pts = []
                    for pt in start_pts:
                        nx, ny = self._modify_map_pt(pt[0], pt[1])
                        if len(pt) > 2:
                            new_pts.append([nx, ny, pt[2]])
                        else:
                            new_pts.append([nx, ny])
                    stroke["points"] = new_pts
                    _pat_new = _map_pat(stroke, self._modify_map_pt)
                    _set_pat(stroke, _pat_new)
                    self._invalidate_stroke_cache(stroke)
                    if self._store:
                        self._store.update_stroke(
                            stroke["id"], stroke.get("op"),
                            stroke.get("color", ""),
                            stroke.get("width", 4.0), new_pts,
                            pat=_pat_new)
                self._sel_grid = None
                self._plain = None
                self._update_selection_style()
                self._render_all()
                self._bump()
                if changes:
                    self._push_undo({"type": "modify", "changes": changes})
                self._bump_thumbs()
            self._modify_preview = None
            self._modify_base_rect = None
            self._modify_snapshot = None
            self._preview_base = None
            self.selectionChanged.emit()
        except Exception as e:
            plugin_logger.debug(f"提交旋转态缩放失败: {e}")
            self._modify_preview = None
            self._modify_base_rect = None
            self._modify_snapshot = None
            self._update_selection_style()
            self.selectionChanged.emit()
        except Exception as e:
            plugin_logger.debug(f"结束旋转态缩放失败: {e}")

    # ---------- 形状线：端点手柄 ----------
    def _selection_all_lines(self):
        """选中项非空且全部是形状线（决定端点手柄还是矩形+四角）。"""
        if not self._selection:
            return False
        sel = set(self._selection)
        found = False
        for s in self._strokes:
            if s.get("id") in sel and s.get("op") == "pen":
                if not _line_style_of(s):
                    return False
                found = True
        return found

    @Slot(int, int)
    def beginLineHandle(self, stroke_id, which):
        """按下线端点手柄（which 0=起点 1=终点）：快照旧几何，拖拽合并为一次撤销。
        坐标系：原点那端不给手柄（空间直角），且端点只能沿该轴原方向伸缩。
        """
        sid = int(stroke_id)
        which = int(which)
        for st in self._strokes:
            if st.get("id") != sid or not _line_style_of(st):
                continue
            drag = None
            info = self._coord_axis_ends().get(sid)
            if info is not None:
                org, has0, has1 = info
                if not (has1 if which == 1 else has0):
                    return
                pts = st.get("points") or []
                end = pts[-1] if which == 1 else pts[0]
                dx, dy = float(end[0]) - org[0], float(end[1]) - org[1]
                ln = math.hypot(dx, dy)
                if ln < 1e-6:
                    return
                drag = (float(org[0]), float(org[1]), dx / ln, dy / ln)
            self.beginModify()
            self._line_handle = (sid, which)
            self._axis_drag = drag
            return

    @Slot(float, float)
    def dragLineHandle(self, x, y):
        """拖拽端点并实时重绘；坐标系端点只能沿原方向、不得越过原点。"""
        x, y = self._v2c(x, y)
        if not self._line_handle:
            return
        sid, which = self._line_handle
        if self._axis_drag:
            ox, oy, ux, uy = self._axis_drag
            t = (float(x) - ox) * ux + (float(y) - oy) * uy
            t = max(t, _AXIS_MIN_LEN)   # 不越过原点（且 ≥ 最短轴长）
            x, y = ox + ux * t, oy + uy * t
        for s in self._strokes:
            if s.get("id") != sid:
                continue
            pts = s.get("points") or []
            if len(pts) < 2:
                return
            pts[0 if which == 0 else len(pts) - 1] = [float(x), float(y)]
            # 端点变化 → 线条自身成为新的 pat 基准（清旧相位）
            _set_pat(s, None)
            self._invalidate_stroke_cache(s)
            self._sel_grid = None
            self._plain = None
            self._preview_base = None
            self._compute_selection_rect(reset_rot=False)   # 不重置旋转姿态
            if self._store:
                self._store.update_stroke(s["id"], s.get("op", "pen"),
                                          s.get("color", ""),
                                          float(s.get("width", 4.0)), s["points"],
                                          pat="")
            self._render_all()
            self._bump()
            self.selectionChanged.emit()
            return

    @Slot()
    def endLineHandle(self):
        if not self._line_handle:
            return
        self._line_handle = None
        self._axis_drag = None
        self.endModify()
        self._bump_thumbs()

    @Slot(float)
    def setSelectionWidth(self, w):
        w = float(w)
        if w <= 0 or not self._selection:
            return
        changes = []
        for s in self._strokes:
            if s.get("id") not in self._selection or s.get("op") != "pen":
                continue
            old = _snap_stroke(s)
            s["width"] = w
            self._invalidate_stroke_cache(s)
            changes.append({"id": s.get("id"), "old": old})
            if self._store:
                self._store.update_stroke(s["id"], s.get("op"), s.get("color", ""),
                                          w, s["points"])
        if changes:
            self._push_undo({"type": "modify", "changes": changes})
        self._update_selection_style()
        self._render_all()
        self._bump()
        self.selectionChanged.emit()
        self._bump_thumbs()

    @Slot(str)
    def setSelectionColor(self, color):
        if not self._selection:
            return
        color = color or ""
        changes = []
        for s in self._strokes:
            if s.get("id") not in self._selection or s.get("op") != "pen":
                continue
            old = _snap_stroke(s)
            s["color"] = color
            self._invalidate_layers([s])   # 颜色固化进预烘焙图层 → 失效图层
            changes.append({"id": s.get("id"), "old": old})
            if self._store:
                self._store.update_stroke(s["id"], s.get("op"), color,
                                          s.get("width", 4.0), s["points"])
        if changes:
            self._push_undo({"type": "modify", "changes": changes})
        self._update_selection_style()
        self._render_all()
        self._bump()
        self.selectionChanged.emit()
        self._bump_thumbs()

    @Slot(str)
    def setSelectionLineStyle(self, style):
        """统一改选中形状线的线型；手绘笔迹不参与。"""
        if not self._selection or style not in _LINE_SHAPES:
            return
        changes = []
        for s in self._strokes:
            if s.get("id") not in self._selection or s.get("op") != "pen":
                continue
            cur = _line_style_of(s)
            if not cur or cur == style:
                continue          # 手绘笔迹 / 已是该线型 → 跳过（不产生无谓撤销）
            old = _snap_stroke(s)
            s["style"] = style
            self._invalidate_stroke_cache(s)
            changes.append({"id": s.get("id"), "old": old})
            if self._store:
                self._store.update_stroke(s["id"], s.get("op"), s.get("color", ""),
                                          float(s.get("width", 4.0)), s["points"],
                                          style)
        if changes:
            self._push_undo({"type": "modify", "changes": changes})
        self._update_selection_style()
        self._render_all()
        self._bump()
        self.selectionChanged.emit()
        self._bump_thumbs()

    # ---------- 多页：注册表 ----------
    def _load_page_registry(self):
        if not self._store:
            return None
        try:
            p = os.path.join(self._store.data_dir, "pages.json")
            if not os.path.exists(p):
                return None
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def _save_page_registry(self):
        if not self._store:
            return
        try:
            p = os.path.join(self._store.data_dir, "pages.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"pages": [pg.get("file") for pg in self._pages],
                           "current": self._page_index}, f, ensure_ascii=False)
        except Exception as e:
            plugin_logger.debug(f"保存页注册表失败: {e}")

    def _sync_current_page_file(self):
        if self._store and 0 <= self._page_index < len(self._pages):
            self._pages[self._page_index]["file"] = self._store.current_file()
            self._save_page_registry()

    # ---------- 多页：QML 槽 ----------
    @Slot()
    def prevPage(self):
        self._switch_to_page(self._page_index - 1)

    @Slot()
    def nextPage(self):
        self._switch_to_page(self._page_index + 1)

    @Slot()
    def addPage(self):
        """新增一页（最多 10 页）：保存当前页并新建空白会话。"""
        if len(self._pages) >= 10:
            return
        self.finishPendingDrawing()   # 先收尾正在画的图形
        self.cancelStroke()
        self._pages[self._page_index]["file"] = self._store.current_file() if self._store else None
        self._pages[self._page_index]["strokes"] = self._strokes
        self._pages[self._page_index]["undo"] = self._undo_stack
        # 离开当前页 → 释放预烘焙图层，控制内存
        self._invalidate_layers(self._strokes)
        self._preview_base = None
        if self._store:
            w, h, dpr, mode = self._screen
            self._store.new_session(w, h, dpr, mode, frame=self._frame0)
            new_file = self._store.current_file()
        else:
            new_file = None
        self._strokes = []
        self._sel_grid = None
        self._plain = None
        self._undo_stack = []
        self._pages.append({"file": new_file, "strokes": self._strokes,
                            "undo": self._undo_stack})
        self._page_index = len(self._pages) - 1
        self._sel_poly = None
        self._selection = []
        self._sel_rect = None
        self._sel_active = False
        self._sel_color = ""
        self._sel_width = 0
        self._ensure_image()
        self._image.fill(Qt.transparent)
        self._save_page_registry()
        self._release_other_pages()   # 释放其他页常驻点列（已增量落盘）
        self._fit_view()
        self._restore_undo_from_ops()
        self._render_all()
        self._bump()
        self.selectionChanged.emit()
        self.canUndoChanged.emit()
        self.pageChanged.emit()
        self.pageAdded.emit()   # 增量 append，避免 ListView 全重建
        self._bump_thumbs()

    def _switch_to_page(self, index):
        n = len(self._pages)
        if index < 0 or index >= n or index == self._page_index:
            return
        self.finishPendingDrawing()
        self.cancelStroke()
        self._pages[self._page_index]["file"] = self._store.current_file() if self._store else None
        self._pages[self._page_index]["strokes"] = self._strokes
        self._pages[self._page_index]["undo"] = self._undo_stack
        self._invalidate_layers(self._strokes)
        self._preview_base = None
        self._page_index = index
        page = self._pages[index]
        if self._store:
            if page["file"]:
                if not self._store.open_session(page["file"]):
                    w, h, dpr, mode = self._screen
                    self._store.new_session(w, h, dpr, mode, frame=self._frame0)
                    page["file"] = self._store.current_file()
            else:
                w, h, dpr, mode = self._screen
                self._store.new_session(w, h, dpr, mode, frame=self._frame0)
                page["file"] = self._store.current_file()
        # 惰性页：切回时才从会话文件读回笔迹
        if page.get("strokes") is None:
            page["strokes"] = self._store.load_all() if self._store else []
        self._strokes = page["strokes"]
        self._release_other_pages()   # 释放其他页常驻点列（各页已增量落盘）
        self._sel_grid = None
        self._plain = None
        self._preview_base = None
        self._undo_stack = page["undo"]
        # 切页后旧选择/圈选失效 → 清除
        self._sel_poly = None
        self._selection = []
        self._sel_rect = None
        self._sel_active = False
        self._sel_color = ""
        self._sel_width = 0
        self._save_page_registry()
        self._fit_view()   # 按目标页视框重算缩放/原点
        self._restore_undo_from_ops()
        self._render_all()
        self._bump()
        self.selectionChanged.emit()
        self.canUndoChanged.emit()
        self.pageChanged.emit()
        self._bump_thumbs()

    @Slot(int)
    def switchToPage(self, index):
        self._switch_to_page(int(index))

    # ---------- 数据管理：历史页面 ----------
    def _history_entries(self):
        """data 目录里未打开的 canvas_*.db（= 历史页），按 mtime 倒序。"""
        if not self._store:
            return []
        d = self._store.data_dir
        opened = {str(pg.get("file") or "") for pg in self._pages}
        try:
            names = [n for n in os.listdir(d)
                     if n.startswith("canvas_") and n.endswith(".db")]
        except Exception:
            names = []
        out = []
        for n in names:
            if n in opened:
                continue
            try:
                mt = float(os.path.getmtime(os.path.join(d, n)))
            except Exception:
                continue
            out.append({"file": n, "mtime": mt,
                        "title": time.strftime("%Y-%m-%d %H:%M", time.localtime(mt))})
        out.sort(key=lambda e: -e["mtime"])
        return out

    @Property('QVariantList', notify=historyChanged)
    def historyPages(self):
        return self._history_entries()

    @Slot()
    def clearDataManagerCache(self):
        """数据管理页关闭时清历史缩略图缓存。"""
        self._hist_thumb_cache.clear()

    @Slot(str)
    def openHistoryPage(self, name):
        """打开历史页：把笔迹读进当前页之后新建的一页（页数可超过 10）。
        只读打开历史文件 → 新建会话 → 逐笔写入 → 插到 _page_index+1 并切过去。
        """
        base = os.path.basename(str(name or ""))
        if not self._store or not base:
            return
        src = os.path.join(self._store.data_dir, base)
        if not os.path.exists(src):
            return
        self.finishPendingDrawing()
        self.cancelStroke()
        # 保存当前页内存状态
        self._pages[self._page_index]["file"] = self._store.current_file() if self._store else None
        self._pages[self._page_index]["strokes"] = self._strokes
        self._pages[self._page_index]["undo"] = self._undo_stack
        self._invalidate_layers(self._strokes)
        self._preview_base = None
        # 读出历史页笔迹（只读，不碰当前会话）
        hist = self._load_page_strokes_readonly(base)
        # 新会话继承来源页视框 → 导入笔迹位置不变
        w, h, dpr, mode = self._screen
        self._store.new_session(w, h, dpr, mode,
                                frame=self._read_page_frame(base) or self._frame0)
        new_file = self._store.current_file()
        strokes = []
        for s in hist:
            sid = self._store.add_stroke(s.get("op", "pen"), s.get("color", ""),
                                         float(s.get("width", 4.0)),
                                         s.get("points") or [],
                                         s.get("style", ""),
                                         pat=s.get("pat"), grp=s.get("grp", ""))
            if sid is not None:
                s["id"] = int(sid)
            strokes.append(s)
        if strokes:
            self._store.set_all_seq([int(s["id"]) for s in strokes
                                     if s.get("id") is not None])
        page = {"file": new_file, "strokes": strokes, "undo": []}
        self._pages.insert(self._page_index + 1, page)
        self._page_index += 1
        self._strokes = strokes
        self._undo_stack = page["undo"]
        self._sel_grid = None
        self._plain = None
        self._preview_base = None
        self._sel_poly = None
        self._selection = []
        self._sel_rect = None
        self._sel_active = False
        self._sel_color = ""
        self._sel_width = 0
        self._ensure_image()
        self._image.fill(Qt.transparent)
        self._save_page_registry()
        self._release_other_pages()
        self._fit_view()
        self._render_all()
        self._bump()
        self.selectionChanged.emit()
        self.canUndoChanged.emit()
        self.pageChanged.emit()
        self.pageAdded.emit()
        self._thumb_cache.clear()
        self._bump_thumbs()   # 版本 +1 → QML 重新请求缩略图
        self.historyChanged.emit() # 这个文件已变成"已打开的页面"

    @Slot(int)
    def deletePage(self, index):
        """删除指定页（0-based）：删会话文件、后面页前移、至少保留 1 页，不可撤销。"""
        index = int(index)
        n = len(self._pages)
        if n <= 1 or index < 0 or index >= n:
            return
        self.finishPendingDrawing()   # 先收尾，否则正在画的形状会随页面消失
        self.cancelStroke()
        # 先写回当前页：操作只改 self._strokes，不写回会让重载丢活动笔迹
        self._pages[self._page_index]["file"] = self._store.current_file() if self._store else None
        self._pages[self._page_index]["strokes"] = self._strokes
        self._pages[self._page_index]["undo"] = self._undo_stack
        self._invalidate_layers(self._strokes)
        self._preview_base = None
        if self._store:
            try:
                self._store.remove_file(self._pages[index].get("file"))
            except Exception as e:
                plugin_logger.debug(f"删除页文件失败: {e}")
        del self._pages[index]
        if self._page_index > index:
            self._page_index -= 1
        elif self._page_index >= len(self._pages):
            self._page_index = len(self._pages) - 1
        page = self._pages[self._page_index]
        if self._store:
            if page["file"]:
                if not self._store.open_session(page["file"]):
                    w, h, dpr, mode = self._screen
                    self._store.new_session(w, h, dpr, mode, frame=self._frame0)
                    page["file"] = self._store.current_file()
            else:
                w, h, dpr, mode = self._screen
                self._store.new_session(w, h, dpr, mode, frame=self._frame0)
                page["file"] = self._store.current_file()
        # 惰性页：切回时才从会话文件读回笔迹
        if page.get("strokes") is None:
            page["strokes"] = self._store.load_all() if self._store else []
        self._strokes = page["strokes"]
        self._release_other_pages()   # 释放其他页常驻点列（各页已增量落盘）
        self._sel_grid = None
        self._plain = None
        self._undo_stack = page["undo"]
        # 切页后旧选择/圈选失效 → 清除
        self._sel_poly = None
        self._selection = []
        self._sel_rect = None
        self._sel_active = False
        self._sel_color = ""
        self._sel_width = 0
        self._save_page_registry()
        self._fit_view()
        self._restore_undo_from_ops()   # 新当前页的存档撤销栈
        self._render_all()
        self._bump()
        self.selectionChanged.emit()
        self.canUndoChanged.emit()
        self.pageChanged.emit()
        self._thumb_cache.clear()   # 索引重排 → 清缩略图缓存（不 bump 版本）
        self.pageRemoved.emit(index)   # 增量 remove，避免 ListView 全重建
        self.historyChanged.emit()     # 删页会移除文件 → 数据管理页的"历史页面"也可能变

    # ---------- 选择：删除选中 ----------
    @Slot()
    def deleteSelection(self):
        if not self._selection:
            return
        ids = set(self._selection)
        removed = [s for s in self._strokes if s.get("id") in ids]
        if not removed:
            return
        self._strokes = [s for s in self._strokes if s.get("id") not in ids]
        self._sel_grid = None
        self._plain = None
        if self._store:
            for s in removed:
                self._store.delete_stroke(s["id"])
        self._push_undo({"type": "delete", "strokes": [
            dict(_snap_stroke(s), id=int(s.get("id", 0))) for s in removed]})
        self._sel_poly = None
        self._selection = []
        self._sel_rect = None
        self._sel_active = False
        self._sel_color = ""
        self._sel_width = 0
        self._render_all()
        self._bump()
        self.selectionChanged.emit()
        self._bump_thumbs()

    @Slot()
    def cloneSelection(self):
        """克隆选中笔迹：整体偏移 (32,32) 复制并落盘，新笔迹选中，一次撤销全部。"""
        if not self._selection:
            return
        selected = set(self._selection)
        off = 32.0
        # 无存储时手动分配自增 id
        try:
            nxt = max([int(s.get("id", 0)) for s in self._strokes] or [0])
        except Exception:
            nxt = 0
        new_strokes = []
        new_ids = []
        gmap = {}
        for s in self._strokes:
            if s.get("id") not in selected or s.get("op") != "pen":
                continue
            pts = []
            for p in (s.get("points") or []):
                q = [float(p[0]) + off, float(p[1]) + off]
                if len(p) > 2:
                    q.append(p[2])
                pts.append(q)
            color = s.get("color", "") or ""
            width = float(s.get("width", 4.0))
            style = s.get("style", "")
            # pat 一起偏移，克隆体相位一致
            pat = _map_pat(s, lambda px, py: (px + off, py + off))
            # 克隆体是新的立体图形（不能与原图形同组）
            gsrc = s.get("grp") or ""
            gclone = ""
            if gsrc:
                if gsrc not in gmap:
                    gmap[gsrc] = _new_grp()
                gclone = gmap[gsrc]
            sid = None
            if self._store:
                sid = self._store.add_stroke("pen", color, width, pts, style, pat=pat,
                                             grp=gclone)
            if sid is None:
                nxt += 1
                sid = nxt
            _new_sk = {"id": int(sid), "op": "pen", "color": color,
                       "width": width, "style": style,
                       "points": pts}
            _set_pat(_new_sk, pat)
            _set_grp(_new_sk, gclone)
            new_strokes.append(_new_sk)
            new_ids.append(int(sid))
        if not new_strokes:
            return
        self._strokes.extend(new_strokes)
        self._sel_grid = None
        self._plain = None
        self._push_undo({"type": "clone", "ids": list(new_ids)})
        self._sel_poly = None
        self._selection = list(new_ids)
        self._compute_selection_rect()
        self._update_selection_style()
        self._render_all()
        self._bump()
        self.selectionChanged.emit()
        self._bump_thumbs()

    # ---------- 撤销 ----------
    def _push_undo(self, op):
        """压入内存撤销栈并追加到当前会话 ops 表；超条数/字节上限丢最老记录。
        本方法绝不抛异常：调用方先改数据再记撤销，抛出去会跳过重绘导致画面不一致。
        """
        try:
            op = _pack_undo_op(op)
        except Exception as e:
            plugin_logger.debug(f"撤销快照编码失败（已跳过该条撤销记录）: {e}")
            return
        self._undo_stack.append(op)
        try:
            self._trim_undo_stack()
            self.canUndoChanged.emit()
            # ops 表 = 持久化撤销栈，同一条上限
            if self._store and self._undo_limit > 0:
                op["_op_file"] = self._store.current_file()
                oid = self._store.log_op(op.get("type", ""), op)
                if oid is not None:
                    op["_op_id"] = int(oid)
                self._store.trim_ops(self._undo_limit)
        except Exception as e:
            plugin_logger.debug(f"撤销记录后处理失败（不影响画面与内存撤销栈）: {e}")

    @Slot(int)
    def set_undo_limit(self, steps):
        """设置撤销步数上限（0~100，0=关闭）并立即裁剪各页内存栈与 ops 表。"""
        try:
            n = int(steps)
        except Exception:
            n = _UNDO_DEFAULT_STEPS
        n = max(_UNDO_MIN_STEPS, min(_UNDO_MAX_STEPS, n))
        self._undo_limit = n
        try:
            for page in (self._pages or []):
                st = page.get("undo")
                if isinstance(st, list):
                    self._trim_undo_stack(st)
            self._trim_undo_stack(self._undo_stack)
            if self._store:
                self._store.trim_ops(n)
        except Exception as e:
            plugin_logger.debug(f"应用撤销步数上限失败: {e}")
        self.canUndoChanged.emit()

    def _drop_undo_row(self, op):
        """删掉一条撤销记录对应的 ops 行（仅当它属于当前会话文件）。
        清屏链跨文件、id 可能在新文件里撞车 → 用 _op_file 比对。
        """
        oid = op.get("_op_id")
        if oid is None or self._store is None:
            return
        try:
            tag = op.get("_op_file")
            if tag and tag != self._store.current_file():
                return
            self._store.delete_op(oid)
        except Exception as e:
            plugin_logger.debug(f"删除撤销记录失败: {e}")
        op.pop("_op_id", None)

    def _restore_undo_from_ops(self):
        """重开存档时从 ops 表重建撤销栈（仅当内存栈为空，条数受 _undo_limit 约束）。"""
        if not self._store or self._undo_limit <= 0:
            return
        if self._undo_stack:
            return
        try:
            raw = self._store.load_ops(self._undo_limit)
        except Exception as e:
            plugin_logger.debug(f"读取撤销记录失败: {e}")
            return
        if not raw:
            return
        cur_file = self._store.current_file()
        restored = 0
        for d in raw:
            try:
                op = _pack_undo_op(d)
            except Exception:
                continue
            op["_op_id"] = d.get("_op_id")
            op["_op_file"] = cur_file
            self._undo_stack.append(op)
            restored += 1
        if not restored:
            return
        self._trim_undo_stack()
        self.canUndoChanged.emit()
        plugin_logger.info(f"已从 ops 表恢复 {restored} 步撤销")

    def _trim_undo_stack(self, st=None):
        """按条数与字节双上限裁剪撤销栈，从最老的开始丢。"""
        if st is None:
            st = self._undo_stack
        if not st:
            return
        max_ops = min(_UNDO_MAX_OPS, max(0, int(self._undo_limit)))
        total = 0
        for o in st:
            total += o.get("_bytes", 0)
        while st and (len(st) > max_ops or total > _UNDO_BUDGET_BYTES):
            dropped = st.pop(0)   # 深度受上限约束，pop(0) 的 O(n) 可忽略
            total -= dropped.get("_bytes", 0)

    @Slot()
    def undo(self):
        if not self._undo_stack:
            return
        op = self._undo_stack.pop()
        # 记录已用掉 → 同步删 ops 行，否则重启后已撤销的会再出现
        self._drop_undo_row(op)
        try:
            t = op.get("type")
            if t == "add":
                sid = op.get("id")
                self._strokes = [s for s in self._strokes if s.get("id") != sid]
                if self._store:
                    self._store.delete_stroke(sid)
            elif t == "add_many":
                ids = set(int(i) for i in op.get("ids", []))
                if ids:
                    self._strokes = [s for s in self._strokes
                                     if int(s.get("id", -1)) not in ids]
                    if self._store:
                        for sid in ids:
                            self._store.delete_stroke(sid)
            elif t == "clone":
                ids = set(op.get("ids", []))
                if ids:
                    self._strokes = [s for s in self._strokes
                                     if s.get("id") not in ids]
                    if self._store:
                        for sid in ids:
                            self._store.delete_stroke(sid)
            elif t == "clear":
                prev = op.get("prev_file")
                created = op.get("created_file")
                if self._store and prev:
                    # 切回清屏前文件；空白新文件内容已全撤销 → 删除
                    self._store.open_session(prev)
                    self._strokes = self._store.load_all()
                    if created:
                        self._store.remove_file(created)
                    self._sync_current_page_file()
                else:
                    self._strokes = []
            elif t == "delete":
                # 重新落盘并用 _orig_id 排序，保持绘制顺序
                for st in op.get("strokes", []):
                    pts = _unpack_points(st.get("points"))
                    sty = st.get("style", "")
                    sid = None
                    if self._store:
                        sid = self._store.add_stroke(st.get("op", "pen"),
                                                     st.get("color", ""),
                                                     st.get("width", 4.0),
                                                     pts, sty, pat=st.get("pat"),
                                                     grp=st.get("grp", ""))
                    new_sk = {
                        "_orig_id": int(st.get("id", 0)),
                        "id": int(sid) if sid is not None else int(st.get("id", 0)),
                        "op": st.get("op", "pen"),
                        "color": st.get("color", ""),
                        "width": float(st.get("width", 4.0)),
                        "style": sty,
                        "points": pts}
                    _set_pat(new_sk, st.get("pat"))
                    _set_grp(new_sk, st.get("grp"))
                    self._strokes.append(new_sk)
                self._strokes.sort(key=lambda s: s.get("_orig_id", s.get("id", 0)))
                # 重排顺序号：新 id 更大，须与内存顺序一致
                if self._store:
                    self._store.set_all_seq([s["id"] for s in self._strokes])
            elif t == "erase":
                # 删碎片、按原位恢复原笔划（显式 id），最后重排序号
                added = set(op.get("added_ids", []))
                if added:
                    self._strokes = [s for s in self._strokes
                                     if s.get("id") not in added]
                    if self._store:
                        for sid in added:
                            self._store.delete_stroke(sid)
                for item in op.get("removed", []):
                    old = item.get("old") or {}
                    old_id = int(item.get("id", 0))
                    stroke = {"id": old_id,
                              "op": old.get("op", "pen"),
                              "color": old.get("color", ""),
                              "width": float(old.get("width", 4.0)),
                              "style": old.get("style", ""),
                              "points": _unpack_points(old.get("points"))}
                    _set_pat(stroke, old.get("pat"))
                    _set_grp(stroke, old.get("grp"))
                    idx = min(int(item.get("index", 0)), len(self._strokes))
                    self._strokes.insert(idx, stroke)
                    if self._store:
                        self._store.insert_stroke(old_id, stroke["op"],
                                                  stroke["color"], stroke["width"],
                                                  stroke["points"],
                                                  stroke["style"],
                                                  pat=stroke.get("pat"),
                                                  grp=stroke.get("grp", ""))
                if self._store:
                    self._store.set_all_seq([s["id"] for s in self._strokes])
            elif t == "modify":
                for ch in op.get("changes", []):
                    sid = ch.get("id")
                    old = ch.get("old") or {}
                    for s in self._strokes:
                        if s.get("id") == sid:
                            s["op"] = old.get("op", s.get("op", "pen"))
                            s["color"] = old.get("color", "")
                            s["width"] = float(old.get("width", 4.0))
                            # 旧快照无 style 键时不动，避免把虚线降级成实线
                            if "style" in old:
                                s["style"] = old.get("style", "")
                            _set_pat(s, old.get("pat"))
                            _set_grp(s, old.get("grp"))
                            s["points"] = _unpack_points(old.get("points"))
                            self._invalidate_stroke_cache(s)
                            if self._store:
                                self._store.update_stroke(
                                    sid, s["op"], s["color"], s["width"],
                                    s["points"], s["style"], pat=s.get("pat") or "",
                                    grp=s.get("grp") or "")
                            break
        except Exception as e:
            plugin_logger.debug(f"撤销失败: {e}")
        # 撤销后旧选择可能失效 → 清除
        self._sel_grid = None
        self._plain = None
        self._sel_poly = None
        self._selection = []
        self._sel_rect = None
        self._sel_active = False
        self._sel_color = ""
        self._sel_width = 0
        self._render_all()
        self._bump()
        self.selectionChanged.emit()
        self.canUndoChanged.emit()
        self._bump_thumbs()   # 撤销 → 页面缩略图刷新

    # ---------- 选择/撤销属性 ----------
    @Property(bool, notify=selectionChanged)
    def hasSelection(self):
        return bool(self._sel_active and self._selection)

    def _line_handles_data(self):
        """选中线的首末端点（含拖拽预览映射）；非"全是线"返回空。
        预览期间须按同一变换映射，否则手柄不跟线动；坐标系端点由 has0/has1 决定。
        """
        if not self._selection_all_lines():
            return []
        sx = sy = 1.0
        dx = dy = 0.0
        bx = by = 0.0
        mp = self._modify_preview
        if (isinstance(mp, (tuple, list)) and len(mp) == 4
                and not isinstance(mp[0], str) and self._modify_base_rect):
            sx, sy, dx, dy = (float(v) for v in mp)
            bx, by = float(self._modify_base_rect[0]), float(self._modify_base_rect[1])
        ends = self._coord_axis_ends()
        sel = set(self._selection)
        out = []
        for s in self._strokes:
            if s.get("id") in sel and _line_style_of(s):
                pts = s.get("points") or []
                if len(pts) >= 2:
                    x0, y0 = float(pts[0][0]), float(pts[0][1])
                    x1, y1 = float(pts[-1][0]), float(pts[-1][1])
                    info = ends.get(int(s.get("id", -1)))
                    has0 = True if info is None else bool(info[1])
                    has1 = True if info is None else bool(info[2])
                    out.append({"id": int(s.get("id", 0)),
                                "x0": bx + dx + (x0 - bx) * sx,
                                "y0": by + dy + (y0 - by) * sy,
                                "x1": bx + dx + (x1 - bx) * sx,
                                "y1": by + dy + (y1 - by) * sy,
                                "has0": has0,
                                "has1": has1})
        return out

    def _coord_axis_ends(self):
        """当前选择里的完整坐标系 → {笔划 id: (原点, 可拖端0, 可拖端1)}。
        整组都在选择里且全是 arrow 直线才算；端点离原点 >0.5px 才有手柄。
        """
        out = {}
        if not self._selection:
            return out
        sel = set(self._selection)
        picked = {}
        for s in self._strokes:
            g = str(s.get("grp") or "")
            if g and s.get("id") in sel:
                picked.setdefault(g, []).append(s)
        for g, got in picked.items():
            members = [s for s in self._strokes if str(s.get("grp") or "") == g]
            if len(members) < 2 or len(got) != len(members):
                continue   # 组不完整或被切过 → 不按坐标系处理
            ok = True
            for s in members:
                if (s.get("op") != "pen"
                        or str(s.get("style") or "") != _AXIS_ARROW_STYLE
                        or len(s.get("points") or []) < 2):
                    ok = False
                    break
            if not ok:
                continue
            org = self._coord_axis_origin(members)
            if org is None:
                continue
            for s in members:
                pts = s.get("points") or []
                p0 = (float(pts[0][0]), float(pts[0][1]))
                p1 = (float(pts[-1][0]), float(pts[-1][1]))
                has0 = math.hypot(p0[0] - org[0], p0[1] - org[1]) > 0.5
                has1 = math.hypot(p1[0] - org[0], p1[1] - org[1]) > 0.5
                out[int(s.get("id", -1))] = (org, has0, has1)
        return out

    @staticmethod
    def _coord_axis_origin(sts):
        """坐标系原点：所有轴的共同起点，否则两轴交点；算不出返回 None。"""
        p0 = [(float(s["points"][0][0]), float(s["points"][0][1])) for s in sts]
        if all(abs(p[0] - p0[0][0]) < 0.5 and abs(p[1] - p0[0][1]) < 0.5 for p in p0):
            return p0[0]
        if len(sts) == 2:
            t0 = (float(sts[0]["points"][-1][0]), float(sts[0]["points"][-1][1]))
            t1 = (float(sts[1]["points"][-1][0]), float(sts[1]["points"][-1][1]))
            return _axis_lines_cross(p0[0], t0, p0[1], t1)
        return None

    @Property('QVariantList', notify=selectionChanged)
    def selectionLineHandles(self):
        """选中项全是形状线时返回各线首末端点（视口坐标），供 QML 画端点手柄。"""
        out = []
        for h in self._line_handles_data():
            d = dict(h)
            d["x0"], d["y0"] = self._c2v(h.get("x0", 0.0), h.get("y0", 0.0))
            d["x1"], d["y1"] = self._c2v(h.get("x1", 0.0), h.get("y1", 0.0))
            out.append(d)
        return out

    @Slot(float, float, result='QVariantList')
    def hitLineEndpoint(self, x, y):
        """命中端点手柄返回 [id, which]（0=起点 1=终点），未命中返回 []。
        手柄纯视觉不挂 MouseArea（模型重建会丢 grab）；半径恒为屏幕 16px，需 / _view_s。
        """
        x, y = self._v2c(x, y)
        best = []
        _vs = self._view_s if self._view_s > 0 else 1.0
        _r = 16.0 / _vs          # 命中半径：屏幕上恒 16px（缩放≠1 时画布单位更大/更小）
        best_d2 = _r * _r
        for h in self._line_handles_data():
            cand = []
            if h.get("has0") is not False:
                cand.append((0, h["x0"], h["y0"]))
            if h.get("has1") is not False:
                cand.append((1, h["x1"], h["y1"]))
            for which, hx, hy in cand:
                d2 = (hx - x) ** 2 + (hy - y) ** 2
                if d2 <= best_d2:
                    best_d2 = d2
                    best = [int(h["id"]), int(which)]
        return best

    @Property(str, notify=selectionChanged)
    def selectionLineStyle(self):
        if not self._selection_all_lines():
            return ""
        sel = set(self._selection)
        styles = set()
        for s in self._strokes:
            if s.get("id") in sel and _line_style_of(s):
                styles.add(_line_style_of(s))
        return styles.pop() if len(styles) == 1 else ""

    @Property('QVariantList', notify=selectionChanged)
    def selectionRect(self):
        """选中范围 [x, y, w, h]（视口坐标：位置映射、宽高乘缩放）。"""
        if not self._sel_rect:
            return []
        r = self._sel_rect
        x, y = self._c2v(r[0], r[1])
        s = self._view_s if self._view_s > 0 else 1.0
        return [x, y, float(r[2]) * s, float(r[3]) * s]

    @Property(str, notify=selectionChanged)
    def selectionColor(self):
        return self._sel_color

    @Property(float, notify=selectionChanged)
    def selectionWidth(self):
        return self._sel_width

    @Property(float, notify=selectionChanged)
    def selectionRotation(self):
        """本选择累计旋转角（顺时针正）；旋转后框保持姿态，重选归零。"""
        return self._sel_rot_deg

    @Property(bool, notify=canUndoChanged)
    def canUndo(self):
        return bool(self._undo_stack)

    # ---------- 多页属性 ----------
    @Property(int, notify=pageChanged)
    def pageCount(self):
        return len(self._pages)

    @Property(int, notify=pageChanged)
    def currentPage(self):
        return self._page_index

    @Property(bool, notify=pageChanged)
    def canGoPrev(self):
        return self._page_index > 0

    @Property(bool, notify=pageChanged)
    def canGoNext(self):
        return self._page_index < len(self._pages) - 1

    @Property(bool, notify=pageChanged)
    def canAddPage(self):
        return len(self._pages) < 10

    @Property(int, notify=thumbsChanged)
    def thumbVersion(self):
        return self._thumb_version

    @Property(float, constant=True)
    def canvasAspect(self):
        cw, ch = self._canvas_size
        return (cw / ch) if ch > 0 else 1.0

    @Property("QVariantList", notify=pageChanged)
    def pageMtimes(self):
        """各已打开页面文件的修改时间（秒），与页码一一对应，取不到给 0。"""
        out = []
        base = getattr(self._store, "data_dir", "") if self._store else ""
        for p in self._pages:
            mt = 0.0
            f = p.get("file") if isinstance(p, dict) else None
            if f and base:
                try:
                    mt = os.path.getmtime(os.path.join(base, f))
                except OSError:
                    mt = 0.0
            out.append(mt)
        return out


class WhiteboardImageProvider(QQuickImageProvider):
    """image://whiteboard/... 图片提供者：canvas 主画布 / thumb 指定页 / hist 历史页缩略图。"""

    def __init__(self, backend):
        super().__init__(QQuickImageProvider.Image)
        self._backend = backend

    def requestImage(self, id, size, requestedSize):
        if id.startswith("hist"):
            name = ""
            try:
                for kv in id.split("?")[1].split("&"):
                    if kv.startswith("file="):
                        name = kv[5:]
                        break
            except Exception:
                name = ""
            return self._backend.history_thumb(name)
        if id.startswith("thumb"):
            page = 0
            try:
                for kv in id.split("?")[1].split("&"):
                    if kv.startswith("page="):
                        page = int(kv[5:])
                        break
            except Exception:
                page = 0
            return self._backend.page_thumb(page)
        return self._backend.image()


class LessonsBackend(QObject):
    lessonsUpdated = Signal()
    themeChanged = Signal(bool)
    themeAccentChanged = Signal()
    positionChanged = Signal()
    widthChanged = Signal()
    opacityChanged = Signal()
    scrollRequested = Signal(int)
    modeChanged = Signal()
    fontChanged = Signal()  
    bgOpacityChanged = Signal()
    scaleFactorChanged = Signal()
    switchingChanged = Signal()
    edgeHidingChanged = Signal()   # 贴边隐藏动画进行中：QML 暂时禁用按钮点击
    popupOpenChanged = Signal()
    layerChanged = Signal()
    countdownStyleChanged = Signal()
    remainingTextChanged = Signal()
    widgetRadiusChanged = Signal()
    miniModeChanged = Signal()   # 迷你模式（QML 0.7 缩放/自动隐藏）
    hoverFadeChanged = Signal() # 悬停渐隐开关（QML 淡出/拦截列表事件）
    settingsDialogOpenChanged = Signal()  # 设置对话框打开（悬停渐隐/透明输入须让路）
    hoverFadeFactorChanged = Signal()  # 渐隐因子（notify 驱动 QML 渐变）
    activeToolChanged = Signal()
    lineStyleChanged = Signal()    # 形状线型变化（菜单高亮/切形状工具）
    penWidthChanged = Signal()
    penColorChanged = Signal()

    def __init__(self, plugin):
        super().__init__()
        self.plugin = plugin
        self._popup_open = False
        self._lessons = []
        self._display_items = []
        self._current_lesson_id = ""
        self._next_lesson_id = ""
        self._current_state = 0
        self._is_dark = False
        self._theme_accent = _rin_theme_color()
        self._ui_x = 0
        self._ui_y = 0
        self._ui_anchor = "centercenter"  # 锚点（QML 缩放原点用）
        self._ui_width = DEFAULT_UI_WIDTH
        self._opacity = 0
        self._mode = "normal"
        self._mini_mode = False           # 迷你模式（跟随主程序配置）
        self._current_icon = "ic_fluent_question_20_regular"
        self._current_remaining_text = ""
        self._font_family = ""
        self._font_weight = 400

        self._auto_close_timer = QTimer()
        self._auto_close_timer.timeout.connect(self._on_auto_close_timeout)
        self._auto_close_timer.setSingleShot(True)
        self._in_auto_close_status = False
        self._prev_auto_close_status = None   # 上次 current_status（检测下课转换）

        self._switching = False
        self._edge_hiding = False

        self._mask_hide_refs = 0

        self._layer_topmost = False
        self._layer_bottommost = False

        self._countdown_style = "default"
        self._update_countdown_style()

        self._anim_optimize_active = False
        self._anim_optimize_timer = QTimer()
        self._anim_optimize_timer.setSingleShot(True)
        self._anim_optimize_timer.timeout.connect(self._on_anim_optimize_timeout)

        self._update_font()

        self._bg_opacity = 1.0
        self._update_bg_opacity

        self._scale_factor = 1.0
        self._update_scale_factor()

        self._update_mini_mode()

        self._hover_fade = False
        self._update_hover_fade()
        self._hover_fade_factor = 1.0

        self._widget_radius = 27.0
        self._update_widget_radius()

        self._active_tool = 0
        self._prev_tool = 0        # 形状画完回退目标
        self._line_style = ""      # 形状线型 id；空=未选
        # 笔粗细 2/3/4.5/6 px；颜色空串=跟随模式（浅色黑/深色白）
        self._pen_width = 3.0
        self._pen_color = ""

    @Slot(int)
    def setActiveTool(self, tool):
        """设置当前绘图工具：0=选择 1=笔 2=橡皮 3=形状；切出形状工具时清空 lineStyle。"""
        tool = int(tool)
        if tool in (0, 1, 2):
            self._prev_tool = tool   # 供形状画完回退
        if tool != 3 and self._line_style:
            self._line_style = ""
            self.lineStyleChanged.emit()
        if tool != self._active_tool:
            self._active_tool = tool
            self.activeToolChanged.emit()

    @Slot(str)
    def setLineStyle(self, style):
        """选中线型/图形并切到形状工具（画完自动回退）。"""
        if (style not in _LINE_SHAPES and style not in _SHAPE_KINDS
                and style not in _SOLID_MENU_KINDS
                and style not in _AXIS_MENU_KINDS):
            return
        if self._active_tool in (0, 1, 2):
            self._prev_tool = self._active_tool
        if style != self._line_style:
            self._line_style = style
            self.lineStyleChanged.emit()
        if self._active_tool != 3:
            self._active_tool = 3
            self.activeToolChanged.emit()

    @Slot()
    def finishShape(self):
        """形状画完：工具回到进入前那个，并清空线型（下次须重选）。"""
        tool_changed = False
        if self._active_tool == 3:
            self._active_tool = self._prev_tool if self._prev_tool in (0, 1, 2) else 1
            tool_changed = True
        if self._line_style:
            self._line_style = ""
            self.lineStyleChanged.emit()
        if tool_changed:
            self.activeToolChanged.emit()

    @Slot(float)
    def setPenWidth(self, width):
        """笔划粗细：2/3/4.5/6 px（4.5=半粗）。"""
        width = float(width)
        if width != self._pen_width:
            self._pen_width = width
            self.penWidthChanged.emit()

    @Slot(str)
    def setPenColor(self, color):
        """笔迹颜色名；空串=自动（mono）。"""
        if color != self._pen_color:
            self._pen_color = color or ""
            self.penColorChanged.emit()

    @Property(int, notify=activeToolChanged)
    def activeTool(self):
        return self._active_tool

    @Property(str, notify=lineStyleChanged)
    def lineStyle(self):
        """当前形状线型 id；空=未选。"""
        return self._line_style

    @Property('QVariantList', constant=True)
    def lineStyleItems(self):
        """形状菜单线型条目 [{id, name}]。"""
        return [{"id": k, "name": _LINE_SHAPE_NAMES[k]} for k in _LINE_SHAPES]

    @Property('QVariantList', constant=True)
    def shapeItems(self):
        """形状菜单图形条目 [{id, name}]。"""
        return [{"id": k, "name": _SHAPE_KIND_NAMES[k]} for k in _SHAPE_KINDS]

    @Property('QVariantList', constant=True)
    def solidItems(self):
        """形状菜单立体图形条目 [{id, name}]。"""
        return [{"id": k, "name": _SOLID_KIND_NAMES.get(k, k)}
                for k in _SOLID_MENU_KINDS]

    @Property('QVariantList', constant=True)
    def axisItems(self):
        """形状菜单坐标系条目 [{id, name}]，每行两列。"""
        return [{"id": k, "name": _AXIS_KIND_NAMES[k]} for k in _AXIS_MENU_KINDS]

    @Property(float, notify=penWidthChanged)
    def penWidth(self):
        return self._pen_width

    @Property(str, notify=penColorChanged)
    def penColor(self):
        """当前笔迹颜色名；未选为 mono（黑/白随模式切换）。"""
        return self._pen_color or "mono"

    def set_ui_opacity(self, opacity):
        if opacity != self._opacity:
            self._opacity = opacity
            self.opacityChanged.emit()

    def _update_bg_opacity(self):
        try:
            configs = self.plugin._configs
            if configs:
                self._bg_opacity = getattr(configs.preferences, 'opacity', 1.0)
            else:
                self._bg_opacity = 1.0
        except Exception:
            self._bg_opacity = 1.0
        self.bgOpacityChanged.emit()

    def _update_scale_factor(self):
        try:
            configs = self.plugin._configs
            if configs:
                self._scale_factor = getattr(configs.preferences, 'scale_factor', 1.0)
            else:
                self._scale_factor = 1.0
        except Exception:
            self._scale_factor = 1.0
        self.scaleFactorChanged.emit()

    def _update_widget_radius(self):
        """按 widget_corner_radius 换算：min(27, r*27/16)；读不到→27。"""
        try:
            configs = self.plugin._configs
            if configs:
                r = getattr(configs.preferences, 'widget_corner_radius', None)
                if r is not None:
                    self._widget_radius = min(27.0, float(r) * 27.0 / 16.0)
                else:
                    self._widget_radius = 27.0
            else:
                self._widget_radius = 27.0
        except Exception:
            self._widget_radius = 27.0
        self.widgetRadiusChanged.emit()

    def _update_mini_mode(self):
        """跟随主程序 preferences.mini_mode。"""
        try:
            configs = self.plugin._configs
            if configs:
                mini = bool(getattr(configs.preferences, 'mini_mode', False))
            else:
                mini = False
        except Exception:
            mini = False
        if mini != self._mini_mode:
            self._mini_mode = mini
            self.miniModeChanged.emit()

    def _update_hover_fade(self):
        """跟随主程序 interactions.hover_fade。"""
        try:
            configs = self.plugin._configs
            if configs:
                hv = bool(getattr(configs.interactions, 'hover_fade', False))
            else:
                hv = False
        except Exception:
            hv = False
        if hv != self._hover_fade:
            self._hover_fade = hv
            self.hoverFadeChanged.emit()

    def _update_font(self):
        try:
            configs = self.plugin._configs
            if configs:
                prefs = configs.preferences
                self._font_family = getattr(prefs, 'font', 'Microsoft YaHei')
                self._font_weight = getattr(prefs, 'font_weight', 600)
            else:
                self._font_family = "Microsoft YaHei"
                self._font_weight = 600
        except Exception as e:
            plugin_logger.debug(f"读取字体配置失败: {e}，使用默认值")
            self._font_family = "Microsoft YaHei"
            self._font_weight = 600
        self.fontChanged.emit()

    def _get_entry_full_name(self, entry):
        entry_type = entry.get("type", "")
        if entry_type == "class":
            subject_id = entry.get("subjectId")
            if subject_id and subject_id in self.plugin._subjects_name_map:
                return self.plugin._subjects_name_map[subject_id]
            return "课程"
        elif entry_type == "activity":
            title = entry.get("title", "")
            if title:
                return title
            return "活动"
        elif entry_type == "break":
            return "课间"
        elif entry_type == "preparation":
            return "预备"
        else:
            return "未知"

    def update_lessons(self):
        entries = self.plugin.api.runtime.current_day_entries
        if not entries:
            self._lessons = []
            self._display_items = [{
                "type": "placeholder",
                "icon": "ic_fluent_text_bullet_list_dismiss_20_regular",
                "text": "今天还没有课程 ~"
            }]
            self._current_lesson_id = ""
            self._next_lesson_id = ""
            self.lessonsUpdated.emit()
            plugin_logger.info("没有课程需要显示，添加占位提示")
            return

        self.plugin._update_subjects_map()

        all_entries = entries
        n = len(all_entries)

        def should_show(entry):
            e_type = entry.get("type", "")
            if e_type == "break":
                return False
            if e_type == "activity" and entry.get("title") in ["大课间", "升旗", "晚读/晚练", "备考", "进考场"]:
                return False
            return True

        show_flags = [should_show(e) for e in all_entries]

        display_items = []
        lessons = []
        filtered_ids = set()

        last_displayed_end = None

        for i, entry in enumerate(all_entries):
            if not show_flags[i]:
                continue

            entry_id = entry.get("id", "")
            entry_type = entry.get("type", "")
            title = entry.get("title", "")
            abbr = self.plugin._get_entry_abbr(entry)
            full_name = self._get_entry_full_name(entry)
            is_class = (entry_type == "class")

            if last_displayed_end is not None:
                current_start = _time_to_minutes(entry.get("startTime"))
                gap = current_start - last_displayed_end
                if gap >= 15:
                    display_items.append({"type": "separator"})

            lesson_item = {
                "type": "lesson",
                "id": entry_id,
                "abbr": abbr,
                "fullName": full_name,
                "isClass": is_class
            }
            display_items.append(lesson_item)
            lessons.append(lesson_item)
            filtered_ids.add(entry_id)

            last_displayed_end = _time_to_minutes(entry.get("endTime"))

        if not display_items:
            display_items.append({
                "type": "placeholder",
                "icon": "ic_fluent_text_bullet_list_dismiss_20_regular",
                "text": "今天还没有课程 ~"
            })

        self._display_items = display_items
        self._lessons = lessons

        current = self.plugin.api.runtime.current_entry
        if current and current.get("type") == "class":
            self._current_lesson_id = current.get("id", "")
        else:
            self._current_lesson_id = ""

        next_lesson_id = ""
        next_entries = self.plugin.api.runtime.next_entries
        if next_entries:
            for ne in next_entries:
                if ne.get("id") in filtered_ids and ne.get("type") == "class":
                    next_lesson_id = ne.get("id", "")
                    break
        self._next_lesson_id = next_lesson_id

        # 不能只看 current_status：临近下课会返回 preparation，会误判非上课。
        self._current_state = 1 if (current and current.get("type") == "class") else 0
        self.lessonsUpdated.emit()

        self._update_current_icon_and_remaining()
        self._check_auto_close()

    def _get_auto_close_delay_ms(self):
        """读取自动关闭延迟并换算毫秒（单位 sec/min）。"""
        try:
            delay = self.plugin.settings_backend.getInt("auto_close_delay")
        except Exception:
            delay = 3
        if delay < 0:
            delay = 0
        try:
            unit = self.plugin.settings_backend.getString("auto_close_unit")
        except Exception:
            unit = "min"
        if unit == "sec":
            return delay * 1000
        return delay * 60 * 1000

    def _check_auto_close(self, force_restart=False):
        """仅在下课（进入 break）时启动延迟计时；上课/活动中止。force_restart 用于设置变更后重启。"""
        try:
            enabled = self.plugin.settings_backend.getBool("auto_close_after_class")
        except Exception:
            enabled = True
        if not enabled:
            self._in_auto_close_status = False
            self._auto_close_timer.stop()
            return
        if self._mode == "normal":
            # 特殊模式未打开：不计时，也不更新 prev
            self._in_auto_close_status = False
            self._auto_close_timer.stop()
            return
        current_status = self.plugin.api.runtime.current_status
        prev = self._prev_auto_close_status
        self._prev_auto_close_status = current_status
        if current_status == "break":
            if prev != "break":
                if not self._in_auto_close_status:
                    self._in_auto_close_status = True
                    self._auto_close_timer.start(self._get_auto_close_delay_ms())
            elif force_restart and self._in_auto_close_status:
                self._auto_close_timer.start(self._get_auto_close_delay_ms())
        else:
            if self._in_auto_close_status:
                self._in_auto_close_status = False
                self._auto_close_timer.stop()

    def _on_auto_close_timeout(self):
        try:
            enabled = self.plugin.settings_backend.getBool("auto_close_after_class")
        except Exception:
            enabled = True
        if self._mode != "normal" and enabled:
            self.exitSpecialMode()
            delay_ms = self._get_auto_close_delay_ms()
            plugin_logger.info(f"自动关闭特殊模式：课间/活动持续 {delay_ms // 1000} 秒")

    def _set_remaining_text(self, text):
        """更新剩余时间文本并通知（不依赖 lessonsUpdated，避免时序不同步）。"""
        if text != self._current_remaining_text:
            self._current_remaining_text = text
            self.remainingTextChanged.emit()

    def _update_current_icon_and_remaining(self):
        current_entry = self.plugin.api.runtime.current_entry

        if current_entry:
            subject_id = current_entry.get("subjectId")
            if subject_id:
                try:
                    schedule = self.plugin.api._app.schedule_manager.schedule
                    if schedule and hasattr(schedule, 'subjects'):
                        for subj in schedule.subjects:
                            if subj.id == subject_id and subj.icon:
                                self._current_icon = subj.icon
                                break
                        else:
                            e_type = current_entry.get("type", "")
                            if e_type == "class":
                                self._current_icon = "ic_fluent_class_20_regular"
                            elif e_type == "break":
                                self._current_icon = "ic_fluent_shifts_activity_20_filled"
                            elif e_type == "activity":
                                self._current_icon = "ic_fluent_alert_20_regular"
                            elif e_type == "preparation":
                                self._current_icon = "ic_fluent_hourglass_half_20_regular"
                            else:
                                self._current_icon = "ic_fluent_question_20_regular"
                except Exception as e:
                    plugin_logger.debug(f"获取科目图标失败: {e}")
                    self._current_icon = "ic_fluent_question_20_regular"
            else:
                e_type = current_entry.get("type", "")
                if e_type == "class":
                    self._current_icon = "ic_fluent_class_20_regular"
                elif e_type == "break":
                    self._current_icon = "ic_fluent_shifts_activity_20_filled"
                elif e_type == "activity":
                    self._current_icon = "ic_fluent_alert_20_regular"
                elif e_type == "preparation":
                    self._current_icon = "ic_fluent_hourglass_half_20_regular"
                else:
                    self._current_icon = "ic_fluent_question_20_regular"
        else:
            self._current_icon = "ic_fluent_accessibility_20_regular"

        remaining = self.plugin.api.runtime.remaining_time
        if not remaining:
            self._set_remaining_text("")
            return

        minutes = remaining.get("minute", 0)
        seconds = remaining.get("second", 0)
        total_seconds = minutes * 60 + seconds

        # 大字号用英文缩写
        if self._countdown_style == "large":
            if total_seconds < 60:
                secs = max(1, total_seconds)
                if self._current_state == 1:
                    self._set_remaining_text(f"{secs} sec")
                else:
                    self._set_remaining_text(f"{secs} sec 后")
            else:
                mins = round(total_seconds / 60)
                if self._current_state == 1:
                    self._set_remaining_text(f"{mins} min")
                else:
                    self._set_remaining_text(f"{mins} min 后")
            return

        if total_seconds < 60:
            secs = max(1, total_seconds)
            if self._current_state == 1:
                self._set_remaining_text(f"剩 {secs} 秒")
            else:
                self._set_remaining_text(f"{secs} 秒后上课")
        else:
            mins = round(total_seconds / 60)
            if self._current_state == 1:
                self._set_remaining_text(f"剩 {mins} 分钟")
            else:
                self._set_remaining_text(f"{mins} 分钟后上课")

    def set_dark_theme(self, is_dark):
        if self._is_dark != is_dark:
            self._is_dark = is_dark
            self.themeChanged.emit(is_dark)

    def set_theme_accent(self, color):
        color = color or ""
        if color != self._theme_accent:
            self._theme_accent = color
            self.themeAccentChanged.emit()

    def set_ui_width(self, width):
        if width != self._ui_width and width > 0:
            self._ui_width = width
            self.widthChanged.emit()
            self.update_position()

    def update_position(self, trigger_anim_optimize=False):
        """按配置计算 UI 位置。trigger_anim_optimize=True 表示纯平移（宽度未变，可临时禁用 mask）。"""
        try:
            configs = self.plugin._configs
            prefs = configs.preferences
            interactions = configs.interactions
            anchor = prefs.widgets_anchor
            offset_x = prefs.widgets_offset_x
            offset_y = prefs.widgets_offset_y
            hide = interactions.hide.state

            old_x, old_y = self._ui_x, self._ui_y

            scale_factor = prefs.scale_factor if hasattr(prefs, 'scale_factor') else 1.0
            mini_mode = prefs.mini_mode if hasattr(prefs, 'mini_mode') else False
            base_height = 56 if mini_mode else 100
            widgets_height = base_height * scale_factor

            screen = QGuiApplication.primaryScreen().availableGeometry()
            screen_width = screen.width()
            screen_height = screen.height()
            ui_width = self._ui_width

            parts = anchor.split("_")
            if len(parts) != 2:
                self._ui_anchor = "centercenter"
                x = (screen_width - ui_width) // 2
                y = 132
            else:
                vert, horz = parts[0].lower(), parts[1].lower()
                h_side = horz if horz in ("left", "right", "center") else "center"
                v_side = vert if vert in ("top", "bottom") else "center"
                self._ui_anchor = h_side + v_side

                if vert == "top":
                    if hide and horz == "center":
                        y = -UI_HEIGHT + 24
                    else:
                        y = 8 + widgets_height + offset_y
                elif vert == "bottom":
                    if hide and horz == "center":
                        y = screen_height - 24
                    else:
                        y = screen_height - UI_HEIGHT - offset_y - widgets_height + 40
                else:
                    y = 132

                if horz == "left":
                    if hide:
                        x = -ui_width + 24
                    else:
                        x = offset_x
                elif horz == "right":
                    if hide:
                        x = screen_width - 24
                    else:
                        x = screen_width - ui_width - offset_x
                elif horz == "center":
                    x = (screen_width - ui_width) // 2 + offset_x
                else:
                    x = (screen_width - ui_width) // 2

            self._ui_x = int(x)
            self._ui_y = int(y)

            # 须在 positionChanged.emit() 前，否则其触发 _update_mask
            if trigger_anim_optimize and (self._ui_x != old_x or self._ui_y != old_y):
                self._maybe_begin_translate_anim()

            self.positionChanged.emit()

            new_opacity = 0 if hide else 1
            self.set_ui_opacity(new_opacity)

        except Exception as e:
            plugin_logger.error(f"计算位置失败: {e}")
            screen = QGuiApplication.primaryScreen().availableGeometry()
            self._ui_x = (screen.width() - self._ui_width) // 2
            self._ui_y = 132
            self.positionChanged.emit()
            self.set_ui_opacity(1)

    def request_scroll_to_current(self):
        target_id = self._current_lesson_id or self._next_lesson_id
        if not target_id:
            return
        for i, lesson in enumerate(self._lessons):
            if lesson["id"] == target_id:
                for idx, item in enumerate(self._display_items):
                    if item.get("type") == "lesson" and item.get("id") == target_id:
                        self.scrollRequested.emit(idx)
                        break
                break

    def _set_mode(self, mode):
        if self._mode != mode:
            self._mode = mode
            self.modeChanged.emit()
            # 笔色跟随模式时通知 QML 刷新菜单
            if not self._pen_color:
                self.penColorChanged.emit()
            # 切换模式时重置自动关闭计时，以当前状态为基准。
            self._in_auto_close_status = False
            self._auto_close_timer.stop()
            if mode != "normal":
                try:
                    self._prev_auto_close_status = self.plugin.api.runtime.current_status
                except Exception:
                    self._prev_auto_close_status = None

    @Slot()
    def enterWhiteboard(self):
        self._set_mode("whiteboard")

    @Slot()
    def enterBlackboard(self):
        self._set_mode("blackboard")

    @Slot()
    def exitSpecialMode(self):
        self._set_mode("normal")

    @Slot()
    def enterHandboardMode(self):
        """进入手写板模式：仅交互智能平板按钮触发，按设置进黑板/白板。"""
        try:
            st = getattr(self.plugin, "settings_backend", None)
            if st is None or st.getString("device_type") != "interactive_panel":
                return
            action = st.getString("special_mode_action")
            if action == "whiteboard":
                self._set_mode("whiteboard")
            else:
                self._set_mode("blackboard")
        except Exception as e:
            plugin_logger.debug(f"进入手写板模式失败: {e}")

    @Slot()
    def openClassSwap(self):
        try:
            app = getattr(self.plugin.api, "_app", None)
            mgr = getattr(app, "window_manager", None) if app is not None else None
            if mgr is not None and hasattr(mgr, "openClassSwap"):
                mgr.openClassSwap()
            else:
                plugin_logger.debug("主程序无换课窗口管理接口(window_manager.openClassSwap)")
        except Exception as e:
            plugin_logger.debug(f"打开换课窗口失败: {e}")

    @Slot()
    def hideWidgetMask(self):
        """请求移除 mask（引用计数）；非正常模式忽略，避免引用泄漏。"""
        if self.mode != "normal":
            return
        try:
            self._mask_hide_refs += 1
            if self.plugin.window:
                self.plugin._mask_enabled = False
                self.plugin.window.setMask(QRegion())
        except Exception as e:
            plugin_logger.debug(f"移除 mask 失败: {e}")

    @Slot()
    def showWidgetMask(self):
        """释放 mask 占用；计数归零且正常模式时恢复。"""
        if self.mode != "normal":
            return
        try:
            self._mask_hide_refs = max(0, self._mask_hide_refs - 1)
            if self.plugin.window and self._mask_hide_refs == 0:
                self.plugin._mask_enabled = True
                self.plugin._update_mask()
        except Exception as e:
            plugin_logger.debug(f"恢复 mask 失败: {e}")

    def _maybe_begin_translate_anim(self):
        """平移动画开始 → 临时禁用 mask（复用引用计数，700ms 兜底恢复）。"""
        try:
            enabled = self.plugin.settings_backend.getBool("animation_performance")
        except Exception:
            enabled = True
        if not enabled:
            return
        if self.mode != "normal":
            return
        if self._anim_optimize_active:
            return
        self._anim_optimize_active = True
        self._mask_hide_refs += 1
        try:
            if self.plugin.window:
                self.plugin._mask_enabled = False
                self.plugin.window.setMask(QRegion())
        except Exception as e:
            plugin_logger.debug(f"禁用 mask（动画优化）失败: {e}")
        # 兜底：动画结束信号丢失时强制恢复
        self._anim_optimize_timer.start(700)

    @Slot()
    def endTranslateAnim(self):
        if not self._anim_optimize_active:
            return
        self._anim_optimize_active = False
        self._anim_optimize_timer.stop()
        try:
            self._mask_hide_refs = max(0, self._mask_hide_refs - 1)
            if self.plugin.window and self._mask_hide_refs == 0:
                self.plugin._mask_enabled = True
                self.plugin._update_mask()
        except Exception as e:
            plugin_logger.debug(f"恢复 mask（动画优化）失败: {e}")

    def _on_anim_optimize_timeout(self):
        if not self._anim_optimize_active:
            return
        self._anim_optimize_active = False
        try:
            self._mask_hide_refs = max(0, self._mask_hide_refs - 1)
            if self.plugin.window and self._mask_hide_refs == 0:
                self.plugin._mask_enabled = True
                self.plugin._update_mask()
        except Exception as e:
            plugin_logger.debug(f"兜底恢复 mask 失败: {e}")

    @Slot()
    def holdTopmost(self):
        """浮层打开：强制所有插件窗口置顶（引用计数），并置 popupOpen 供 QML flags。"""
        try:
            self.plugin._topmost_refs += 1
            self._set_popup_open(True)
            self.plugin._apply_topmost_all(True)
        except Exception as e:
            plugin_logger.debug(f"置顶失败: {e}")

    @Slot()
    def settingsDialogOpened(self):
        """QML 设置对话框打开前调用：登记状态并确保主窗口可见。"""
        p = getattr(self, "plugin", None)
        if p is not None and hasattr(p, "_on_settings_dialog_opened"):
            p._on_settings_dialog_opened()

    @Slot()
    def settingsDialogClosed(self):
        """QML 设置对话框关闭后调用：恢复贴边/迷你显隐。"""
        p = getattr(self, "plugin", None)
        if p is not None and hasattr(p, "_on_settings_dialog_closed"):
            p._on_settings_dialog_closed()

    @Slot()
    def releaseTopmost(self):
        """释放置顶占用；计数归零后恢复图层策略（弹窗期间变化的图层在此时补应用）。"""
        try:
            self.plugin._topmost_refs = max(0, self.plugin._topmost_refs - 1)
            if self.plugin._topmost_refs == 0:
                self._set_popup_open(False)
                self.plugin._apply_topmost_all(False)
                if self.mode == "normal":
                    self.plugin._layer_apply_pending = False
                    self.plugin._apply_layer_flags()
        except Exception as e:
            plugin_logger.debug(f"恢复窗口层级失败: {e}")

    def _set_popup_open(self, value):
        value = bool(value)
        if value != self._popup_open:
            self._popup_open = value
            self.popupOpenChanged.emit()

    @Property(bool, notify=popupOpenChanged)
    def popupOpen(self):
        return self._popup_open

    def _notify_settings_dialog_open(self):
        self.settingsDialogOpenChanged.emit()

    @Property(bool, notify=settingsDialogOpenChanged)
    def settingsDialogOpen(self):
        """插件设置对话框是否打开（QML flags 据此禁用透明输入）。"""
        p = getattr(self, "plugin", None)
        return bool(getattr(p, "_settings_dialog_open", False))

    @Slot(result=bool)
    def isUiAboveTaskbar(self):
        try:
            return self.plugin._is_above_taskbar()
        except Exception:
            return True

    def _get_main_widgets_layer(self):
        try:
            return self.plugin._configs.preferences.widgets_layer
        except Exception:
            return "top"

    def _update_layer_state(self):
        """按插件设置 + 主程序 widgets_layer 计算置顶/置底（follow 跟随主程序）。"""
        try:
            strategy = self.plugin.settings_backend.getString("widgets_layer")
        except Exception:
            strategy = "follow"
        if strategy not in ("follow", "top", "bottom"):
            strategy = "follow"

        topmost = False
        bottommost = False
        if strategy == "top":
            topmost = True
        elif strategy == "bottom":
            bottommost = True
        else:  # follow：跟随主程序
            main_layer = self._get_main_widgets_layer()
            if main_layer == "top":
                topmost = True
            elif main_layer == "bottom":
                bottommost = True

        if topmost != self._layer_topmost or bottommost != self._layer_bottommost:
            self._layer_topmost = topmost
            self._layer_bottommost = bottommost
            self.layerChanged.emit()

    @Property(bool, notify=layerChanged)
    def layerTopmost(self):
        return self._layer_topmost

    @Property(bool, notify=layerChanged)
    def layerBottommost(self):
        return self._layer_bottommost

    def _update_countdown_style(self):
        """读取倒计时样式（default/large）并通知 QML。"""
        try:
            style = self.plugin.settings_backend.getString("countdown_style")
        except Exception:
            style = "default"
        if style not in ("default", "large"):
            style = "default"
        if style != self._countdown_style:
            self._countdown_style = style
            self.countdownStyleChanged.emit()

    @Property(str, notify=countdownStyleChanged)
    def countdownStyle(self):
        return self._countdown_style

    @Property(str, notify=modeChanged)
    def mode(self):
        return self._mode

    @Property(int, notify=positionChanged)
    def uiX(self):
        return self._ui_x

    @Property(int, notify=positionChanged)
    def uiY(self):
        return self._ui_y

    @Property(str, notify=positionChanged)
    def anchorPoint(self):
        """小组件锚点（QML 选缩放原点用）。"""
        return self._ui_anchor

    @Property(int, notify=widthChanged)
    def uiWidth(self):
        # 胶囊宽度 = 主程序小组件总宽（主程序错位已修复，不再右缘内收）
        return max(self._ui_width, 1)

    @Property(float, notify=opacityChanged)
    def uiOpacity(self):
        return self._opacity

    @Property(list, notify=lessonsUpdated)
    def displayItems(self):
        return self._display_items

    @Property(str, notify=lessonsUpdated)
    def currentLessonId(self):
        return self._current_lesson_id

    @Property(str, notify=lessonsUpdated)
    def nextLessonId(self):
        return self._next_lesson_id

    @Property(int, notify=lessonsUpdated)
    def currentState(self):
        return self._current_state

    @Property(bool, notify=themeChanged)
    def isDarkTheme(self):
        return self._is_dark

    @Property(str, notify=themeAccentChanged)
    def themeAccent(self):
        return self._theme_accent

    @Property(str, notify=lessonsUpdated)
    def currentIcon(self):
        return self._current_icon

    @Property(str, notify=remainingTextChanged)
    def currentRemainingText(self):
        return self._current_remaining_text

    @Property(str, notify=fontChanged)
    def fontFamily(self):
        return self._font_family

    @Property(int, notify=fontChanged)
    def fontWeight(self):
        return self._font_weight

    @Property(float, notify=bgOpacityChanged)
    def bgOpacity(self):
        return self._bg_opacity

    @Property(float, notify=scaleFactorChanged)
    def scaleFactor(self):
        return self._scale_factor

    @Property(float, notify=widgetRadiusChanged)
    def widgetRadius(self):
        """外围圆角（已按主程序 widget_corner_radius 换算，未乘缩放）。"""
        return self._widget_radius

    @Property(bool, notify=miniModeChanged)
    def miniMode(self):
        """主程序 preferences.mini_mode（QML 0.7 缩放/自动隐藏）。"""
        return self._mini_mode

    @Property(bool, notify=hoverFadeChanged)
    def hoverFade(self):
        """主程序 interactions.hover_fade（QML 淡出非按钮区/拦截列表事件）。"""
        return self._hover_fade

    def set_hover_fade_factor(self, value):
        value = float(value)
        if abs(value - self._hover_fade_factor) > 1e-3:
            self._hover_fade_factor = value
            self.hoverFadeFactorChanged.emit()

    @Property(float, notify=hoverFadeFactorChanged)
    def hoverFadeFactor(self):
        """渐隐因子（QML opacity 绑定，notify 驱动渐变）。"""
        return self._hover_fade_factor

    def set_switching(self, value):
        if value != self._switching:
            self._switching = bool(value)
            self.switchingChanged.emit()

    @Property(bool, notify=switchingChanged)
    def switching(self):
        return self._switching

    def set_edge_hiding(self, value):
        """贴边隐藏动画进行中（滑出到窗口真正 hide 之间）：QML 据此禁点按钮，避免动画中被切换模式。"""
        value = bool(value)
        if value != self._edge_hiding:
            self._edge_hiding = value
            self.edgeHidingChanged.emit()

    @Property(bool, notify=edgeHidingChanged)
    def edgeHiding(self):
        return self._edge_hiding


class SettingsBackend(QObject):
    """插件设置后端：默认值写死在 DEFAULT_SETTINGS，settings.json 按需生成。

    写入即落盘；读取时配置无该键用默认值；resetDefaults 删除配置文件。
    """

    settingsChanged = Signal()

    def __init__(self, plugin):
        super().__init__()
        self.plugin = plugin
        self._config_path = os.path.join(plugin.PATH, SETTINGS_CONFIG_FILENAME)
        self._config = self._load_config()
        self._plugin_meta = self._load_plugin_meta()

    def _load_plugin_meta(self):
        """读取 cwplugin.json；缺失/损坏返回空 dict。"""
        try:
            meta_path = os.path.join(self.plugin.PATH, "cwplugin.json")
            if os.path.exists(meta_path):
                with open(meta_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception as e:
            plugin_logger.debug(f"读取插件元数据失败: {e}")
        return {}

    @Property(str, constant=True)
    def pluginName(self):
        return self._plugin_meta.get("name", "LessonBoard")

    @Property(str, constant=True)
    def pluginVersion(self):
        return self._plugin_meta.get("version", "0.0.0")

    @Property(str, constant=True)
    def pluginAuthor(self):
        return self._plugin_meta.get("author", "")

    @Property(str, constant=True)
    def pluginUrl(self):
        return self._plugin_meta.get("url", "")

    @Property(str, constant=True)
    def pluginDescription(self):
        return self._plugin_meta.get("description", "")

    def _load_config(self):
        try:
            if os.path.exists(self._config_path):
                with open(self._config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception as e:
            plugin_logger.debug(f"读取设置失败（使用默认值）: {e}")
        return {}

    def _save_config(self):
        try:
            with open(self._config_path, "w", encoding="utf-8") as f:
                json.dump(self._config, f, ensure_ascii=False, indent=2)
            plugin_logger.debug(f"设置已保存: {self._config_path}")
        except Exception as e:
            plugin_logger.debug(f"保存设置失败: {e}")

    @Slot(str, result=bool)
    def getBool(self, key):
        return self._config.get(key, DEFAULT_SETTINGS.get(key, False))

    @Slot(str, bool)
    def setBool(self, key, value):
        value = bool(value)
        if self._config.get(key) == value:
            return
        self._config[key] = value
        self._save_config()
        self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def deviceType(self):
        """设备类型：interactive_panel / projector。"""
        return self._config.get("device_type", DEFAULT_SETTINGS.get("device_type", "interactive_panel"))

    @Property(str, notify=settingsChanged)
    def specialModeAction(self):
        """手写板模式按钮进入的模式：blackboard / whiteboard。"""
        return self._config.get("special_mode_action", DEFAULT_SETTINGS.get("special_mode_action", "blackboard"))

    @Property(bool, notify=settingsChanged)
    def hideInMiniMode(self):
        """迷你模式时隐藏灵动条（仅一般模式）。"""
        return bool(self._config.get("hide_in_mini_mode", DEFAULT_SETTINGS.get("hide_in_mini_mode", False)))

    @Slot(str, result=str)
    def getString(self, key):
        return self._config.get(key, DEFAULT_SETTINGS.get(key, ""))

    @Slot(str, str)
    def setString(self, key, value):
        value = str(value)
        if self._config.get(key) == value:
            return
        self._config[key] = value
        self._save_config()
        self.settingsChanged.emit()

    @Slot(str, result=int)
    def getInt(self, key):
        try:
            return int(self._config.get(key, DEFAULT_SETTINGS.get(key, 0)))
        except Exception:
            return int(DEFAULT_SETTINGS.get(key, 0))

    @Slot(str, int)
    def setInt(self, key, value):
        value = int(value)
        if self._config.get(key) == value:
            return
        self._config[key] = value
        self._save_config()
        self.settingsChanged.emit()

    @Slot()
    def resetDefaults(self):
        try:
            if os.path.exists(self._config_path):
                os.remove(self._config_path)
                plugin_logger.info(f"已删除配置文件（恢复默认设置）: {self._config_path}")
        except Exception as e:
            plugin_logger.debug(f"删除配置文件失败: {e}")
        self._config = {}
        self.settingsChanged.emit()

    @Property(bool, notify=settingsChanged)
    def hasConfig(self):
        return os.path.exists(self._config_path)


class Plugin(CW2Plugin):
    def __init__(self, api):
        super().__init__(api)
        self._subjects_map = {}
        self._subjects_name_map = {}
        self.backend = None
        self.is_dark_theme = False
        self.engine = None
        self.window = None
        self.ui_item = None
        self.ui_loader = None
        self._ui_ready_checked = False
        self._layer_timer = None
        self._width_timer = None
        self._scroll_timer = None
        self._theme_timer = None
        self._configs = None
        self._mask_enabled = True
        # 主程序设置页入口（on_load 注册 / on_unload 注销）
        self._settings_entry_path = None
        self.settings_backend = None
        # 日志 handler id（on_unload 移除，否则 Windows 文件占用删不掉插件目录）
        self._log_handler_id = None
        # 浮层置顶引用计数：>0 时所有插件窗口置顶
        self._topmost_refs = 0
        # 插件设置对话框打开状态：打开期间不整窗 hide，只让胶囊透明
        self._settings_dialog_open = False
        # 浮层期间图层状态变化 → 释放置顶占用后补应用一次
        self._layer_apply_pending = False
        # 最近一次由 Python 应用成功的图层状态（用于检测“置底→置顶”的 Windows z-order 坑）
        self._layer_applied_top = False
        self._layer_applied_bottom = False

        self._ui_fade_timeout_timer = None
        self._ui_fade_in_started = False
        self._initial_ui_width = 0

        # 特殊模式专用全屏窗口
        self.special_engine = None
        self.special_window = None

        # 笔迹 SQLite 存储（data/）
        self._stroke_store = None
        # 笔迹后端（随特殊窗口销毁）
        self._wb_backend = None

        # 贴边隐藏状态；_hide_window_timer 等胶囊滑出后再 hide。
        self._edge_hidden = False
        self._hide_window_timer = None

        # 迷你自动隐藏状态（淡出后真正隐藏，避免透明窗口拦截鼠标）。
        self._mini_hidden = False
        self._mini_hide_timer = None

        self._hover_timer = None
        # 悬停输入层：主窗口整窗透明输入（点击穿透），独立小窗口只按钮区 mask 承接点击。
        self._hover_input_engine = None
        self._hover_input_window = None
        self._hover_input_comp = None
        self._hover_input_enabled_flag = False
        self._hover_input_backend = None

        self._cursor_timer = QTimer()
        self._cursor_timer.timeout.connect(self._check_mouse_idle)
        self._last_mouse_pos = None
        self._idle_seconds = 0
        self._cursor_hidden = False

        plugin_logger.info("今日课程插件初始化完成")

    def _setup_logging(self):
        try:
            log_dir = os.path.join(self.PATH, "log")
            os.makedirs(log_dir, exist_ok=True)
            log_file = os.path.join(log_dir, "lessons-displayer.log")
            self._log_handler_id = logger.add(
                log_file,
                rotation="1 MB",
                retention="7 days",
                encoding="utf-8",
                format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <8} | {name}:{function}:{line} - {message}",
                level="DEBUG",
                filter=lambda record: record["extra"].get("plugin") == "lessons-displayer"
            )
            plugin_logger.debug(f"日志文件已创建: {log_file}")
        except Exception as e:
            self._log_handler_id = None
            plugin_logger.error(f"设置插件日志失败: {e}")

    def _remove_logging(self):
        try:
            if getattr(self, "_log_handler_id", None) is not None:
                logger.remove(self._log_handler_id)
                self._log_handler_id = None
                plugin_logger.debug("已移除插件日志处理器")
        except Exception as e:
            plugin_logger.debug(f"移除插件日志处理器失败: {e}")

    def _ensure_engine_import_paths(self, engine):
        """把 RinUI 包目录加入引擎导入路径（新版主程序不注入，缺了 QML 加载失败）。"""
        candidates = []
        try:
            from RinUI.core.config import RINUI_PATH
            candidates.append(str(RINUI_PATH))
        except Exception:
            try:
                import RinUI as _rinui_mod
                candidates.append(os.path.dirname(os.path.dirname(_rinui_mod.__file__)))
            except Exception as e:
                plugin_logger.debug(f"获取 RinUI 导入路径失败: {e}")
                return False
        try:
            existing = set(engine.importPathList())
            added = False
            for p in candidates:
                if p and p not in existing:
                    engine.addImportPath(p)
                    added = True
                    plugin_logger.debug(f"已为引擎添加 RinUI 导入路径: {p}")
            return added
        except Exception as e:
            plugin_logger.debug(f"设置引擎导入路径失败: {e}")
            return False

    def on_load(self):
        # 兼容新版主程序：基类 on_load 设 pid/注册桥（旧版空实现）
        super().on_load()
        self._setup_logging()
        plugin_logger.info("今日课程插件加载成功")

        self.api.runtime.updated.connect(self.on_runtime_updated)
        self.api.theme.changed.connect(self.on_theme_changed)
        plugin_logger.debug("已连接 theme.changed 信号")

        self._update_subjects_map()

        # 深浅色：优先主程序 RinUI 主题，回退系统
        self._init_theme()
        if _HAS_RIN_THEME:
            try:
                RinThemeManager().themeChanged.connect(self._on_rin_theme_changed)
                plugin_logger.debug("已连接 RinUI 主题变化信号")
            except Exception as e:
                plugin_logger.debug(f"连接 RinUI 主题信号失败: {e}")

        self._configs = self.api._app.configs
        self._configs.configChanged.connect(self._on_config_changed)
        plugin_logger.debug("已连接 configChanged 信号")

        self.backend = LessonsBackend(self)
        self.backend.update_lessons()
        self.backend.set_dark_theme(self.is_dark_theme)
        self.backend.update_position()
        # 首次显示前 opacity=0，避免内容直接可见
        self.backend.set_ui_opacity(0)
        self.backend.modeChanged.connect(self._on_mode_changed)
        plugin_logger.debug("已连接 modeChanged 信号")

        self.backend.layerChanged.connect(self._on_layer_changed)
        plugin_logger.debug("已连接 layerChanged 信号")

        self.backend.positionChanged.connect(self._update_mask)
        self.backend.widthChanged.connect(self._update_mask)
        # 迷你切换刷新遮罩（须与 0.7 视觉面积一致）
        self.backend.miniModeChanged.connect(self._update_mask)
        self.backend.miniModeChanged.connect(self._sync_mini_auto_hide)
        self.backend.miniModeChanged.connect(self._sync_hover_fade)
        # 悬停渐隐开关变化立即重配输入层/轮询（不依赖 configChanged 的处理顺序）
        self.backend.hoverFadeChanged.connect(self._sync_hover_fade)

        self.settings_backend = SettingsBackend(self)
        self.settings_backend.settingsChanged.connect(self._on_plugin_settings_changed)
        if self.backend:
            self.backend._update_layer_state()
            # settings_backend 就绪后重读倒计时样式（__init__ 时为 None）
            self.backend._update_countdown_style()
        plugin_logger.debug("已连接 settingsChanged 信号")

        self.engine = QQmlApplicationEngine()
        self._ensure_engine_import_paths(self.engine)
        # 注入 ThemeManager，否则 Utils.primaryColor 停在默认色
        _inject_rin_theme_manager(self.engine)
        self.engine.rootContext().setContextProperty("lessonsBackend", self.backend)
        self.engine.rootContext().setContextProperty("settingsBackend", self.settings_backend)

        qml_path = os.path.join(self.PATH, "qml", "FullScreenWindow.qml")
        plugin_logger.debug(f"加载 QML 文件: {qml_path}")
        qml_url = QUrl.fromLocalFile(qml_path)
        self.engine.load(qml_url)

        if self.engine.rootObjects():
            self.window = self.engine.rootObjects()[0]
            screen = QGuiApplication.primaryScreen().availableGeometry()
            self.window.setProperty("screenWidth", screen.width())
            self.window.setProperty("screenHeight", screen.height())

            self.window.setFlag(Qt.FramelessWindowHint, True)
            self.window.setColor(Qt.transparent)

            self.window.installEventFilter(self)

            self.window.uiReady.connect(self._on_ui_ready)
            plugin_logger.debug("已连接 uiReady 信号")

            try:
                self.window.specialAnimationFinished.connect(self._on_special_animation_finished)
                plugin_logger.debug("已连接 specialAnimationFinished 信号")
            except Exception as e:
                plugin_logger.debug(f"连接 specialAnimationFinished 失败: {e}")

            QTimer.singleShot(5000, self._check_ui_ready_timeout)

            plugin_logger.info("全屏窗口已创建（隐藏状态）")
        else:
            plugin_logger.error("无法创建全屏窗口")

        self._start_theme_polling()
        self._start_layer_sync()
        self._start_scroll_timer()

        # 注册主程序设置页入口
        try:
            ui = getattr(self.api, "ui", None)
            if ui is not None and hasattr(ui, "register_settings_page"):
                self._settings_entry_path = "qml/PluginSettingsEntry.qml"
                ui.register_settings_page(
                    qml_path=self._settings_entry_path,
                    title="LessonBoard",
                    icon="ic_fluent_book_open_20_regular",
                )
                plugin_logger.debug("已在主程序设置页注册插件设置入口")
        except Exception as e:
            plugin_logger.debug(f"注册主程序设置页入口失败: {e}")

    def _on_config_changed(self):
        plugin_logger.debug("配置变化，更新位置、背景不透明度和字体")
        # 先同步贴边显隐，避免隐藏期间白做位置动画
        self._sync_hide_visibility()
        if self.backend:
            self.backend.update_position(trigger_anim_optimize=True)
            self.backend._update_font()
            self.backend._update_bg_opacity()
            self.backend._update_scale_factor()
            self.backend._update_mini_mode()
            self.backend._update_hover_fade()
            self._sync_hover_fade()
            self.backend._update_widget_radius()
            self.backend._update_layer_state()

    def _start_edge_hide_timer(self):
        """滑出动画期间禁止按钮点击，500ms 后真正 hide（避免动画中切模式导致状态错乱）。"""
        if self.backend:
            self.backend.set_edge_hiding(True)
        try:
            if self._hide_window_timer:
                self._hide_window_timer.stop()
            self._hide_window_timer = QTimer()
            self._hide_window_timer.setSingleShot(True)
            self._hide_window_timer.timeout.connect(self._do_edge_hide)
            self._hide_window_timer.start(500)
        except Exception:
            self._do_edge_hide()

    def _stop_edge_hide_timer(self):
        if self._hide_window_timer:
            try:
                self._hide_window_timer.stop()
                self._hide_window_timer.deleteLater()
            except Exception:
                pass
            self._hide_window_timer = None

    def _ensure_window_visible_for_settings(self):
        """设置窗口打开期间主窗口必须可见：隐藏胶囊时只保持 opacity=0，不整窗 hide。"""
        if not (self.window and self.backend) or self.backend.mode != "normal":
            return
        try:
            if self.window.isVisible():
                return
            # 先按当前隐藏态对齐位置/透明度再 show；mask 由 SettingsDialog.openDialog 随后清除
            self.backend.update_position()
            self.window.show()
            plugin_logger.debug("设置窗口打开：已显示插件主窗口（胶囊隐藏时仅保持透明）")
        except Exception as e:
            plugin_logger.debug(f"设置窗口打开时显示主窗口失败: {e}")

    def _on_settings_dialog_opened(self):
        """一般模式设置窗口打开：忽略胶囊隐藏态，确保主窗口可见并禁用悬停渐隐。"""
        self._settings_dialog_open = True
        self._notify_settings_dialog_open_state()
        self._stop_edge_hide_timer()
        self._sync_hover_fade()
        self._ensure_window_visible_for_settings()
        self._sync_hide_visibility()
        self._sync_mini_auto_hide()

    def _on_settings_dialog_closed(self):
        """设置窗口关闭：恢复常规贴边/迷你显隐逻辑。"""
        self._settings_dialog_open = False
        self._notify_settings_dialog_open_state()
        if not (self.window and self.backend):
            return
        if self.backend.mode != "normal":
            self._sync_hover_fade()
            return
        self._sync_hide_visibility()
        self._sync_mini_auto_hide()
        self._sync_hover_fade()

    def _notify_settings_dialog_open_state(self):
        b = getattr(self, "backend", None)
        if b is not None and hasattr(b, "_notify_settings_dialog_open"):
            try:
                b._notify_settings_dialog_open()
            except Exception:
                pass

    def _sync_hide_visibility(self):
        """贴边隐藏时真正 hide 主窗口，解除时恢复；状态始终与主程序 hide.state 对齐。"""
        if not self.window or not self.backend or not self._configs:
            return
        if self.backend.mode != "normal":
            return
        try:
            hide = self._configs.interactions.hide.state
        except Exception as e:
            plugin_logger.debug(f"读取隐藏状态失败: {e}")
            return
        try:
            if hide:
                if self.backend and self.backend._opacity > 0.01:
                    self.backend.set_ui_opacity(0)
                if getattr(self, "_settings_dialog_open", False):
                    # 设置窗口打开：只让胶囊透明，主窗口必须始终保持显示
                    self._stop_edge_hide_timer()
                    self._edge_hidden = True
                    self.backend.set_edge_hiding(False)
                    self._ensure_window_visible_for_settings()
                    return
                if not self.window.isVisible():
                    # 窗口已隐藏：状态对齐即可（无需再排隐藏）
                    self._edge_hidden = True
                    self.backend.set_edge_hiding(False)
                    return
                if not self._edge_hidden:
                    self._edge_hidden = True
                    self._start_edge_hide_timer()
                elif self._hide_window_timer is None:
                    # 特殊模式退出等场景：已标记隐藏但窗口还在，重新排一次隐藏
                    self._start_edge_hide_timer()
            else:
                self._stop_edge_hide_timer()
                self._edge_hidden = False
                self.backend.set_edge_hiding(False)
                if getattr(self, "_settings_dialog_open", False):
                    self._ensure_window_visible_for_settings()
                    if self.window.isVisible() and self.backend._opacity <= 0.01:
                        self.backend.update_position()
                    self._sync_hover_fade()
                    return
                if self.window.isVisible():
                    # 可见但透明度停在隐藏态（快速隐藏/显示残留）：按当前 hide.state 重算
                    if self.backend._opacity <= 0.01:
                        self.backend.update_position()
                elif self.ui_item is not None and not self._mini_hidden:
                    # 先重算位置/透明度再 show，避免亮出贴边隐藏时的屏外坐标或 opacity=0
                    self.backend.update_position()
                    self.window.show()
                    self._enable_mask_and_update()
                    plugin_logger.debug("贴边隐藏解除：已恢复插件主窗口")
                    self._sync_hover_fade()
        except Exception as e:
            plugin_logger.debug(f"同步贴边隐藏窗口失败: {e}")

    def _do_edge_hide(self):
        self._hide_window_timer = None
        try:
            if not (self.window and self.backend):
                return
            if self.backend.mode != "normal":
                # 动画期间切进特殊模式：保留主窗口（它垫在专用窗口下方），退出后再对齐
                self.backend.set_edge_hiding(False)
                self._sync_hover_fade()
                return
            # 以主程序当前 hide.state 为准（快速显隐可能让 _edge_hidden 标记短暂滞后）
            hide_state = self._edge_hidden
            try:
                if self._configs:
                    hide_state = bool(self._configs.interactions.hide.state)
            except Exception:
                pass
            if getattr(self, "_settings_dialog_open", False):
                # 设置窗口打开：不整窗 hide；隐藏时保持胶囊透明，显示时恢复透明度
                self._edge_hidden = bool(hide_state)
                if hide_state:
                    self.backend.set_ui_opacity(0)
                else:
                    self.backend.update_position()
                self.backend.set_edge_hiding(False)
                self._ensure_window_visible_for_settings()
                self._sync_hover_fade()
                return
            if hide_state and self.window.isVisible():
                self._edge_hidden = True
                self.backend.set_ui_opacity(0)
                self.window.hide()
                plugin_logger.debug("贴边隐藏：已隐藏插件主窗口（胶囊滑出后）")
            elif not hide_state:
                self._edge_hidden = False
            self.backend.set_edge_hiding(False)
            self._sync_hover_fade()
        except Exception as e:
            plugin_logger.debug(f"延迟隐藏窗口失败: {e}")

    def _should_mini_auto_hide(self):
        """迷你自动隐藏条件：一般模式 + 迷你 + hide_in_mini_mode。"""
        try:
            if not (self.backend and self.backend.mode == "normal" and self.backend.miniMode):
                return False
            return bool(self.settings_backend and self.settings_backend.getBool("hide_in_mini_mode"))
        except Exception:
            return False

    def _sync_mini_auto_hide(self):
        """迷你自动隐藏同步：满足条件淡出后 hide，解除时恢复（贴边隐藏优先）。"""
        try:
            if not self.window or not self.backend:
                return
            if self.backend.mode != "normal":
                return
            if getattr(self, "_settings_dialog_open", False):
                # 设置窗口打开：不隐藏主窗口；胶囊透明度由 QML miniHideFactor 控制
                if self._mini_hide_timer:
                    try:
                        self._mini_hide_timer.stop()
                        self._mini_hide_timer.deleteLater()
                    except Exception:
                        pass
                    self._mini_hide_timer = None
                if self._mini_hidden:
                    self._mini_hidden = False
                    self._ensure_window_visible_for_settings()
                return
            if self._edge_hidden:
                # 贴边隐藏优先，不叠加迷你状态
                return
            should = self._should_mini_auto_hide()
            if should:
                if not self._mini_hidden and self.window.isVisible():
                    # 等 QML 400ms 淡出结束再 hide
                    try:
                        if self._mini_hide_timer:
                            self._mini_hide_timer.stop()
                        self._mini_hide_timer = QTimer()
                        self._mini_hide_timer.setSingleShot(True)
                        self._mini_hide_timer.timeout.connect(self._do_mini_hide)
                        self._mini_hide_timer.start(500)
                    except Exception:
                        self._do_mini_hide()
            else:
                if self._mini_hide_timer:
                    try:
                        self._mini_hide_timer.stop()
                        self._mini_hide_timer.deleteLater()
                    except Exception:
                        pass
                    self._mini_hide_timer = None
                if self._mini_hidden:
                    self._mini_hidden = False
                    # 主程序仍贴边隐藏时转交贴边流程
                    main_hide = False
                    try:
                        if self._configs:
                            main_hide = bool(self._configs.interactions.hide.state)
                    except Exception:
                        main_hide = False
                    if main_hide and not self.window.isVisible() and not self._edge_hidden:
                        self._edge_hidden = True
                        return
                    if not self.window.isVisible():
                        self.window.show()
                        self._enable_mask_and_update()
                        plugin_logger.debug("迷你自动隐藏解除：已恢复插件主窗口")
                    self._sync_hover_fade()
        except Exception as e:
            plugin_logger.debug(f"同步迷你自动隐藏失败: {e}")

    def _do_mini_hide(self):
        try:
            self._mini_hide_timer = None
            if self.window and not self._edge_hidden and self._should_mini_auto_hide():
                if getattr(self, "_settings_dialog_open", False):
                    self._mini_hidden = False
                    self._ensure_window_visible_for_settings()
                    self._sync_hover_fade()
                    return
                self._mini_hidden = True
                if self.window.isVisible():
                    self.window.hide()
                    plugin_logger.debug("迷你自动隐藏：已彻底隐藏插件主窗口")
                self._sync_hover_fade()
        except Exception as e:
            plugin_logger.debug(f"迷你自动隐藏失败: {e}")

    # 悬停渐隐（坐标判定 + 按钮区 mask 穿透）
    def _should_hover_fade_active(self):
        """悬停渐隐生效条件：开关开、一般模式、可见、未贴边/迷你隐藏。"""
        try:
            if not (self.window and self.backend):
                return False
            if getattr(self, "_settings_dialog_open", False):
                # 设置窗口打开时整窗透明输入会让对话框点不到
                return False
            if self.backend.mode != "normal":
                return False
            if not self.backend.hoverFade:
                return False
            if not self.window.isVisible():
                return False
            if self._edge_hidden or self._mini_hidden:
                return False
            return True
        except Exception:
            return False

    def _hover_to_source(self, lx, ly):
        """窗口坐标 → 源布局坐标；迷你模式视觉 0.7 缩放须反向映射。"""
        try:
            loader = self.ui_loader
            if not (self.backend and self.backend.miniMode and loader):
                return (lx, ly)
            bx = float(loader.property("x"))
            by = float(loader.property("y"))
            w = float(loader.property("width"))
            h = float(loader.property("height"))
            k = 0.7
            vx = lx - bx
            vy = ly - by
            sx = vx / k
            ap = getattr(self.backend, "anchorPoint", "centercenter") or "centercenter"
            if ap.endswith("bottom"):
                sy = h - (h - vy) / k
            elif ap.endswith("top"):
                sy = vy / k
            else:
                oy = h / 2
                sy = oy + (vy - oy) / k
            return (bx + sx, by + sy)
        except Exception:
            return (lx, ly)

    def _hover_buttons_named(self):
        """可见顶部按钮 [(name, 源 x, y, w, h)]。"""
        out = []
        try:
            if not (self.ui_loader and self.window):
                return out
            item = self.ui_loader.property("item")
            if not item:
                return out
            lx = float(self.ui_loader.property("x"))
            ly = float(self.ui_loader.property("y"))

            def push(name):
                btn = self.window.findChild(QObject, name)
                if btn is None and item is not None:
                    btn = item.findChild(QObject, name)
                if btn is None:
                    return
                try:
                    if not bool(btn.property("visible")):
                        return
                    pt = btn.mapToItem(item, QPointF(0, 0))
                    out.append((name, int(lx + pt.x()), int(ly + pt.y()),
                                int(btn.width()), int(btn.height())))
                except Exception:
                    pass

            push("topSwitchButton")
            device = "interactive_panel"
            try:
                if self.settings_backend:
                    device = self.settings_backend.getString("device_type")
            except Exception:
                pass
            if device == "interactive_panel":
                push("topHandboardButton")
            else:
                push("topButton1")
                push("topButton2")
        except Exception as e:
            plugin_logger.debug(f"读取悬停渐隐按钮区失败: {e}")
        return out

    def _hover_fade_button_rects(self):
        return [r[1:] for r in self._hover_buttons_named()]

    def _hover_fade_hit_button(self, sx, sy):
        for (name, bx, by, bw, bh) in self._hover_buttons_named():
            if bx <= sx < bx + bw and by <= sy < by + bh:
                return name
        return None

    def _hover_button_visual_rects(self):
        """按钮视觉屏幕坐标 rects（含迷你 0.7 缩放与停靠边 origin），供输入层定位/mask。"""
        out = []
        try:
            if not (self.ui_loader and self.window):
                return out
            item = self.ui_loader.property("item")
            if not item:
                return out
            lx = float(self.ui_loader.property("x"))
            ly = float(self.ui_loader.property("y"))
            lh = float(self.ui_loader.property("height"))
            mini = bool(self.backend and self.backend.miniMode)
            k = 0.7 if mini else 1.0
            ap = getattr(self.backend, "anchorPoint", "centercenter") or "centercenter"

            def fy(y):
                if ap.endswith("bottom"):
                    return lh - (lh - y) * k
                if ap.endswith("top"):
                    return y * k
                return lh / 2 + (y - lh / 2) * k

            for (name, bx, by, bw, bh) in self._hover_buttons_named():
                ix = bx - lx
                iy = by - ly
                vix = ix * k
                viy = fy(iy)
                g = self.window.mapToGlobal(QPoint(int(lx + vix), int(ly + viy)))
                out.append((name, g.x(), g.y(),
                            max(1, int(bw * k)), max(1, int(bh * k))))
        except Exception as e:
            plugin_logger.debug(f"计算悬停输入层按钮视觉区失败: {e}")
        return out

    def _hover_fade_factor_for_point(self, px, py, btn_rects, cap_rect):
        """按钮区→1，胶囊内非按钮区→0.25，胶囊外→1。"""
        for (bx, by, bw, bh) in btn_rects:
            if bx <= px < bx + bw and by <= py < by + bh:
                return 1.0
        if cap_rect:
            cx, cy, cw, ch = cap_rect
            if cx <= px < cx + cw and cy <= py < cy + ch:
                return 0.25
        return 1.0

    def _update_hover_fade_factor_now(self):
        try:
            if not self._should_hover_fade_active():
                if self.backend and abs(self.backend.hoverFadeFactor - 1.0) > 1e-3:
                    self.backend.set_hover_fade_factor(1.0)
                return
            loader = self.ui_loader
            cap = (int(loader.property("x")), int(loader.property("y")),
                   int(loader.property("width")), int(loader.property("height")))
            local = self.window.mapFromGlobal(QCursor.pos())
            src = self._hover_to_source(int(local.x()), int(local.y()))
            target = self._hover_fade_factor_for_point(
                int(src[0]), int(src[1]), self._hover_fade_button_rects(), cap)
            if abs(target - self.backend.hoverFadeFactor) > 1e-3:
                self.backend.set_hover_fade_factor(target)
        except Exception as e:
            plugin_logger.debug(f"更新悬停渐隐因子失败: {e}")

    def _ensure_hover_timer(self):
        """启动 150ms 坐标轮询。"""
        if self._hover_timer is None:
            self._hover_timer = QTimer()
            self._hover_timer.timeout.connect(self._hover_timer_tick)
        if not self._hover_timer.isActive():
            self._hover_timer.start(150)

    def _stop_hover_timer(self):
        if self._hover_timer is not None:
            self._hover_timer.stop()

    def _hover_timer_tick(self):
        try:
            if not self._should_hover_fade_active():
                self._sync_hover_fade()
                return
            self._update_hover_fade_factor_now()
            self._update_hover_input_geometry()
        except Exception as e:
            plugin_logger.debug(f"悬停渐隐轮询失败: {e}")

    def _sync_hover_fade(self):
        """悬停渐隐同步：生效时主窗口透明输入 + 输入层承接点击 + 轮询；失效时全还原。"""
        try:
            if not (self.window and self.backend):
                return
            if self._should_hover_fade_active():
                if not self._enable_hover_input():
                    return
                self._ensure_hover_timer()
                self._update_hover_fade_factor_now()
            else:
                self._disable_hover_input()
                self._stop_hover_timer()
                if abs(self.backend.hoverFadeFactor - 1.0) > 1e-3:
                    self.backend.set_hover_fade_factor(1.0)
                self._update_mask()          # 恢复常规 mask
        except Exception as e:
            plugin_logger.debug(f"同步悬停渐隐失败: {e}")

    # 悬停输入层（主窗口整窗透明输入 + 独立输入层承接按钮）
    def _enable_hover_input(self):
        """主窗口整窗透明输入（点击穿透），建独立输入层窗口只按钮区 mask 承接点击。"""
        try:
            if not self.window:
                return False
            # 以窗口真实 flags 为准重设（QML flags 绑定重新求值可能把它清掉）
            if not (self.window.flags() & Qt.WindowTransparentForInput):
                self.window.setFlag(Qt.WindowTransparentForInput, True)
            self._hover_input_enabled_flag = True
            if self._hover_input_engine is None:
                if self._hover_input_backend is None:
                    self._hover_input_backend = _HoverInputBackend(self)
                engine = QQmlEngine()
                engine.rootContext().setContextProperty("hoverInputBackend", self._hover_input_backend)
                qml_path = os.path.join(self.PATH, "qml", "HoverInputWindow.qml")
                comp = QQmlComponent(engine)
                comp.loadUrl(QUrl.fromLocalFile(qml_path))
                if comp.isError():
                    plugin_logger.error(f"悬停渐隐输入层加载失败: {comp.errorString()}")
                    engine.deleteLater()
                    return False
                win = comp.create()
                if win is None:
                    plugin_logger.error("悬停渐隐输入层创建失败")
                    engine.deleteLater()
                    return False
                self._hover_input_engine = engine
                self._hover_input_comp = comp
                self._hover_input_window = win
            self._update_hover_input_geometry()
            return True
        except Exception as e:
            plugin_logger.debug(f"启用悬停渐隐输入层失败: {e}")
            return False

    def _disable_hover_input(self):
        try:
            if self.window and (self.window.flags() & Qt.WindowTransparentForInput):
                self.window.setFlag(Qt.WindowTransparentForInput, False)
            self._hover_input_enabled_flag = False
            if self._hover_input_window:
                try:
                    self._hover_input_window.hide()
                    self._hover_input_window.deleteLater()
                except Exception:
                    pass
                self._hover_input_window = None
            if self._hover_input_engine:
                try:
                    self._hover_input_engine.deleteLater()
                except Exception:
                    pass
                self._hover_input_engine = None
            self._hover_input_comp = None
        except Exception as e:
            plugin_logger.debug(f"停用悬停渐隐输入层失败: {e}")

    def _update_hover_input_geometry(self):
        try:
            win = self._hover_input_window
            if not win:
                return
            rects = self._hover_button_visual_rects()
            if not rects:
                win.hide()
                return
            gx = min(r[1] for r in rects)
            gy = min(r[2] for r in rects)
            gx2 = max(r[1] + r[3] for r in rects)
            gy2 = max(r[2] + r[4] for r in rects)
            region = QRegion()
            for (_n, x, y, w, h) in rects:
                region = region.united(QRegion(x - gx, y - gy, w, h))
            cur = win.geometry()
            nw = gx2 - gx
            nh = gy2 - gy
            if (cur.x(), cur.y(), cur.width(), cur.height()) != (gx, gy, nw, nh):
                win.setGeometry(gx, gy, nw, nh)
            win.setMask(region)
            if not win.isVisible():
                win.show()
        except Exception as e:
            plugin_logger.debug(f"刷新悬停渐隐输入层几何失败: {e}")

    def _handle_hover_input_click(self, x, y, button):
        try:
            # mouse.button 是整数 1（Qt.LeftButton），勿与枚举比较
            if button != 1:
                return
            # 贴边隐藏动画进行中：不接受按钮事件（与 LessonsDisplay 的 enabled 门控一致）
            if self.backend and self.backend.edgeHiding:
                return
            win = self._hover_input_window
            if not (win and self.window and self.backend):
                plugin_logger.debug("悬停输入层点击：缺少输入层/显示窗/后端")
                return
            pos = win.position()
            screen = QPoint(int(pos.x()) + int(x), int(pos.y()) + int(y))
            local = self.window.mapFromGlobal(screen)
            src = self._hover_to_source(int(local.x()), int(local.y()))
            name = self._hover_fade_hit_button(int(src[0]), int(src[1]))
            if name == "topSwitchButton":
                self.backend.openClassSwap()
            elif name == "topHandboardButton":
                self.backend.enterHandboardMode()
            elif name == "topButton1":
                self.backend.enterWhiteboard()
            elif name == "topButton2":
                self.backend.enterBlackboard()
        except Exception as e:
            plugin_logger.debug(f"悬停输入层点击处理失败: {e}")

    def _check_mask_health(self):
        """mask 自愈：正常模式无占用可见时，被禁用/清空则重应用。"""
        try:
            if not self.window or not self.backend:
                return
            if self.backend.mode != "normal":
                return
            if not self.window.isVisible():
                return
            if self.backend._mask_hide_refs > 0:
                return
            if self.backend._anim_optimize_active:
                return
            if not self._mask_enabled:
                self._mask_enabled = True
                self._update_mask()
                plugin_logger.debug("mask 自愈：恢复被意外禁用的 mask")
            else:
                cur = self.window.mask()
                if cur is not None and cur.isEmpty():
                    self._update_mask()
                    plugin_logger.debug("mask 自愈：重新应用被清空的 mask")
        except Exception as e:
            plugin_logger.debug(f"mask 自愈检查失败: {e}")

    def _on_plugin_settings_changed(self):
        """插件设置变化：刷新图层/倒计时/自动关闭/笔速/撤销上限。"""
        self._sync_mini_auto_hide()
        if self.backend:
            self.backend._update_layer_state()
            self.backend._update_countdown_style()
            self.backend._update_current_icon_and_remaining()
            # 自动关闭设置变更立即生效（计时中按新延迟重启）
            self.backend._check_auto_close(force_restart=True)
        # 笔速映射变化实时更新白板后端（下一笔生效）
        if getattr(self, "_wb_backend", None) and self.settings_backend:
            try:
                self._wb_backend.set_pen_speed_map(
                    bool(self.settings_backend.getBool("pen_speed_pressure")),
                    self.settings_backend.getString("pen_speed_sensitivity"),
                )
                self._wb_backend.set_undo_limit(
                    self.settings_backend.getInt("undo_max_steps"))
            except Exception as e:
                plugin_logger.debug(f"更新笔触速度映射失败: {e}")

    def _start_layer_sync(self):
        self._layer_timer = QTimer()
        self._layer_timer.timeout.connect(self._sync_window_layer)
        self._layer_timer.start(1000)
        plugin_logger.debug("已启动窗口层级同步定时器")

    def _sync_window_layer(self):
        if not self.window or not self.backend:
            return
        # 浮层打开时跳过，避免 lower 掉置顶窗口
        if self._topmost_refs > 0:
            return
        if self.backend.mode != "normal":
            # 特殊模式持续强制置顶，防任务栏露出
            self._force_topmost()
            return
        try:
            # 重算图层并每秒兜底应用（置顶也可能被系统/其它窗口顶掉，必须持续重申）
            self.backend._update_layer_state()
            self._apply_layer_flags()
        except Exception as e:
            plugin_logger.debug(f"同步窗口层级失败: {e}")
        self._check_mask_health()
        # 贴边显隐/悬停渐隐每秒自愈：快速显隐残留的状态偏差最多 1s 内纠正
        self._sync_hide_visibility()
        self._sync_hover_fade()

    def _apply_layer_flags(self):
        """按图层策略设置 Qt flags + Win32 层级；Python 统一互斥，避免与 QML flags 冲突。"""
        if not self.window or not self.backend:
            return
        try:
            topmost = self.backend.layerTopmost
            bottommost = self.backend.layerBottommost
            SWP_NOMOVE = 0x0002
            SWP_NOSIZE = 0x0001
            SWP_NOACTIVATE = 0x0010

            flags = self.window.flags()
            has_bottom = bool(flags & Qt.WindowStaysOnBottomHint)
            base_flags = flags & ~(Qt.WindowStaysOnTopHint | Qt.WindowStaysOnBottomHint)
            new_flags = base_flags
            if topmost:
                new_flags |= Qt.WindowStaysOnTopHint
            elif bottommost:
                new_flags |= Qt.WindowStaysOnBottomHint

            # Qt/Windows 坑：置底窗口直接切置顶时底层 z-order 更新会覆盖 topmost
            # （WS_EX_TOPMOST 实际不生效，重启插件才正常）。先清成普通窗口过渡一次再置顶；
            # QML flags 绑定可能已抢先写入 top，所以用“上次应用状态”而不是当前 flags 判断。
            from_bottom = has_bottom or getattr(self, "_layer_applied_bottom", False)
            if topmost and from_bottom:
                self.window.setFlags(base_flags)
                if sys.platform == 'win32':
                    hwnd = int(self.window.winId())
                    ctypes.windll.user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0,
                                                      SWP_NOMOVE | SWP_NOSIZE)
                self.window.setFlags(base_flags | Qt.WindowStaysOnTopHint)
            elif new_flags != flags:
                self.window.setFlags(new_flags)

            self._layer_applied_top = bool(topmost)
            self._layer_applied_bottom = bool(bottommost)

            if sys.platform != 'win32':
                return
            hwnd = int(self.window.winId())
            if topmost:
                ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0,
                                                  SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
                self.window.raise_()
            else:
                ctypes.windll.user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0,
                                                  SWP_NOMOVE | SWP_NOSIZE)
                if bottommost:
                    self.window.lower()
        except Exception as e:
            plugin_logger.debug(f"应用图层失败: {e}")

    def _on_layer_changed(self):
        if not self.window or not self.backend:
            return
        if self.backend.mode != "normal":
            return
        if self._topmost_refs > 0:
            # 浮层（设置对话框/右键菜单）占用置顶期间无法改层级：记下，关闭浮层后补应用
            self._layer_apply_pending = True
            return
        self._apply_layer_flags()

    def _start_theme_polling(self):
        self._theme_timer = QTimer()
        self._theme_timer.timeout.connect(self._check_system_theme)
        self._theme_timer.start(1000)
        plugin_logger.debug("已启动主题轮询定时器")

    def _init_theme(self):
        """初始化深浅色：优先主程序 RinUI 主题，回退系统主题。"""
        if _HAS_RIN_THEME:
            try:
                rin_theme = RinThemeManager().get_theme()  # "Light"/"Dark"（Auto 已解析）
                self.is_dark_theme = (rin_theme == "Dark")
                plugin_logger.debug(f"跟随主程序主题: {rin_theme}, 深色模式: {self.is_dark_theme}")
                return
            except Exception as e:
                plugin_logger.debug(f"读取主程序主题失败，回退系统主题，错误: {e}")
        try:
            sys_theme = darkdetect.theme()
            self.is_dark_theme = (sys_theme == "Dark")
            plugin_logger.debug(f"通过 darkdetect 获取初始主题: {sys_theme}, 深色模式: {self.is_dark_theme}")
        except Exception as e:
            self.is_dark_theme = False
            plugin_logger.debug(f"无法获取系统主题，使用默认浅色，错误: {e}")

    def _on_rin_theme_changed(self, actual_theme):
        is_dark = (actual_theme == "Dark")
        if is_dark != self.is_dark_theme:
            plugin_logger.debug(f"主程序主题变化: {actual_theme}, 深色模式: {is_dark}")
            self.is_dark_theme = is_dark
            if self.backend:
                self.backend.set_dark_theme(is_dark)

    def _check_system_theme(self):
        # 主程序改色只写 RinConfig 不发信号，靠 1s 轮询同步强调色
        if self.backend:
            self.backend.set_theme_accent(_rin_theme_color())
        if _HAS_RIN_THEME:
            # 已跟随主程序主题，无需再轮询
            return
        try:
            sys_theme = darkdetect.theme()
            is_dark = (sys_theme == "Dark")
            if is_dark != self.is_dark_theme:
                plugin_logger.debug(f"系统主题变化: {sys_theme}, 深色模式: {is_dark}")
                self.is_dark_theme = is_dark
                if self.backend:
                    self.backend.set_dark_theme(is_dark)
        except Exception as e:
            pass

    def _start_width_polling(self):
        self._width_timer = QTimer()
        self._width_timer.timeout.connect(self._update_widgets_width)
        self._width_timer.start(500)
        plugin_logger.debug("已启动小组件宽度轮询定时器")

    def _update_widgets_width(self):
        if not self.ui_item:
            return
        try:
            root_window = self.api._app.widgets_window.root_window
            if not root_window:
                return
            loader = root_window.findChild(QObject, "widgetsLoader")
            if not loader:
                return

            children = loader.childItems()
            if not children:
                return

            valid_children = []
            for child in children:
                obj_name = child.objectName()
                width = child.width()
                if obj_name != "addWidgetsContainer" and width > 0:
                    valid_children.append(child)

            if not valid_children:
                return

            last_child = valid_children[-1]
            total_width = int(last_child.x() + last_child.width())

            if total_width > 0 and self.backend:
                if total_width != self.backend._ui_width:
                    self.backend.set_ui_width(total_width)
                self.backend._update_mini_mode()
                self.backend._update_hover_fade()
                self._sync_hover_fade()
        except Exception as e:
            plugin_logger.debug(f"计算小组件宽度失败: {e}")

    def _start_scroll_timer(self):
        self._scroll_timer = QTimer()
        self._scroll_timer.timeout.connect(self._request_scroll)
        self._scroll_timer.start(1000)
        plugin_logger.debug("已启动滚动请求定时器")

    def _request_scroll(self):
        if self.backend:
            self.backend.request_scroll_to_current()

    def _check_ui_ready_timeout(self):
        if not hasattr(self, 'ui_item') or not self.ui_item:
            plugin_logger.error("uiReady 信号未在 5 秒内触发，Loader 可能加载失败")
            if self.window:
                plugin_logger.debug(f"窗口对象有效，flags: {self.window.flags()}")
                children = self.window.children()
                plugin_logger.debug(f"窗口共有 {len(children)} 个子对象")
                for i, child in enumerate(children):
                    obj_name = child.objectName()
                    class_name = child.metaObject().className()
                    plugin_logger.debug(f"  [{i}] {class_name}: {obj_name}")

                loader = self.window.findChild(QObject, "uiLoader")
                if loader:
                    status = loader.property("status")
                    error_str = loader.property("errorString")
                    plugin_logger.error(f"Loader status: {status} (0=Null,1=Ready,2=Loading,3=Error), error: {error_str}")
                else:
                    plugin_logger.error("无法找到 uiLoader")
            else:
                plugin_logger.error("窗口对象无效")

    def _on_ui_ready(self):
        plugin_logger.debug("_on_ui_ready 被调用")
        try:
            loader = self.window.findChild(QObject, "uiLoader")
            if not loader:
                plugin_logger.error("无法找到 uiLoader")
                return

            self.ui_loader = loader
            self.ui_item = loader.property("item")
            if not self.ui_item:
                plugin_logger.error("UI 项未加载")
                return

            x = self.ui_item.x()
            y = self.ui_item.y()
            w = self.ui_item.width()
            h = self.ui_item.height()
            plugin_logger.debug(f"UI 项初始位置: ({x}, {y}, {w}, {h})")

            self.ui_loader.xChanged.connect(self._update_mask)
            self.ui_loader.yChanged.connect(self._update_mask)
            self.ui_loader.widthChanged.connect(self._update_mask)
            self.ui_loader.heightChanged.connect(self._update_mask)

            self._update_mask()

            hide = self._configs.interactions.hide.state
            self.backend.set_ui_opacity(0)

            # 宽度变化或 2s 超时即淡入（与宽度动画同步）
            self._ui_fade_in_started = False
            self._initial_ui_width = int(self.backend.uiWidth)
            plugin_logger.debug(f"初始 UI 宽度: {self._initial_ui_width}")

            def do_fade_in():
                if self._ui_fade_in_started:
                    return
                self._ui_fade_in_started = True
                if self._ui_fade_timeout_timer:
                    self._ui_fade_timeout_timer.stop()
                target = 0 if hide else 1
                plugin_logger.info("开始淡入（宽度过渡同步进行）")
                QTimer.singleShot(0, lambda: self.backend.set_ui_opacity(target))

            self._ui_fade_timeout_timer = QTimer()
            self._ui_fade_timeout_timer.setSingleShot(True)
            self._ui_fade_timeout_timer.timeout.connect(do_fade_in)
            self._ui_fade_timeout_timer.start(2000)

            def on_width_first_changed():
                if int(self.backend.uiWidth) != self._initial_ui_width:
                    try:
                        self.backend.widthChanged.disconnect(on_width_first_changed)
                    except Exception:
                        pass
                    do_fade_in()

            self.backend.widthChanged.connect(on_width_first_changed)

            # opacity 保持 0，内容待淡入
            self.window.show()
            plugin_logger.info("窗口已显示，等待宽度变化后淡入")

            self._edge_hidden = False
            self._sync_hide_visibility()
            self._sync_mini_auto_hide()
            self._sync_hover_fade()

            self._sync_window_layer()
            # 就绪后显式应用一次图层（置顶时不会每秒刷新）
            self._apply_layer_flags()
            self._start_width_polling()

            plugin_logger.info("UI 已加载，mask 更新连接已建立")
        except Exception as e:
            plugin_logger.error(f"处理 UI 就绪失败: {e}")

    def _update_mask(self):
        if not self.window:
            return
        if self.backend and self.backend.mode != "normal":
            self.window.setMask(QRegion())
            return
        if self._should_mini_auto_hide():
            return
        if not self._mask_enabled:
            return
        try:
            if self.ui_loader:
                x = int(self.ui_loader.property("x"))
                y = int(self.ui_loader.property("y"))
                w = int(self.ui_loader.property("width"))
                h = int(self.ui_loader.property("height"))
            elif self.backend:
                x = int(self.backend.uiX)
                y = int(self.backend.uiY)
                w = int(self.backend.uiWidth)
                h = UI_HEIGHT
            else:
                return
            # 迷你模式下遮罩按 0.7 缩放：X 恒取左缘，Y 依停靠边收缩。
            if self.backend and self.backend.mode == "normal" and self.backend.miniMode:
                scale = 0.7
                vw = int(w * scale)
                vh = int(h * scale)
                vx = x                       # X 恒取左缘
                ap = getattr(self.backend, "anchorPoint", "centercenter") or "centercenter"
                if ap.endswith("bottom"):
                    vy = y + h - vh
                elif ap.endswith("top"):
                    vy = y
                else:
                    vy = y + (h - vh) // 2
                region = QRegion(vx, vy, vw, vh)
            else:
                region = QRegion(x, y, w, h)
            self.window.setMask(region)
        except Exception as e:
            plugin_logger.error(f"更新 mask 失败: {e}")

    def _check_mouse_idle(self):
        if not self._active_window() or self.backend.mode == "normal":
            return
        pos = QCursor.pos()
        if self._last_mouse_pos == pos:
            self._idle_seconds += 0.5
            if self._idle_seconds >= 4.0 and not self._cursor_hidden:
                self._active_window().setCursor(Qt.BlankCursor)
                self._cursor_hidden = True
        else:
            self._last_mouse_pos = pos
            self._idle_seconds = 0
            if self._cursor_hidden:
                self._active_window().setCursor(Qt.ArrowCursor)
                self._cursor_hidden = False

    def eventFilter(self, obj, event):
        """特殊模式下鼠标按下/移动时恢复隐藏光标。"""
        if self._cursor_hidden:
            try:
                etype = event.type()
                if etype == QEvent.MouseButtonPress or etype == QEvent.MouseMove:
                    win = self._active_window()
                    if win:
                        win.setCursor(Qt.ArrowCursor)
                    self._cursor_hidden = False
                    self._last_mouse_pos = QCursor.pos()
                    self._idle_seconds = 0
            except Exception:
                pass
        # 默认返回 False：不拦截事件
        return False

    def _enable_mask_and_update(self):
        if not self.backend:
            return
        if self.backend.mode != "normal":
            return
        if self.backend._mask_hide_refs > 0:
            return
        if self.backend._anim_optimize_active:
            return
        self._mask_enabled = True
        self._update_mask()

    def _make_foreground_window(self, hwnd):
        """用 AttachThreadInput 绕过前台锁定，把窗口设为系统前台（否则任务栏浮在上层）。"""
        try:
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            if user32.GetForegroundWindow() == hwnd:
                return
            current_tid = kernel32.GetCurrentThreadId()
            fg_hwnd = user32.GetForegroundWindow()
            fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None)
            attached = False
            if fg_tid and fg_tid != current_tid:
                if user32.AttachThreadInput(current_tid, fg_tid, True):
                    attached = True
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            if attached:
                user32.AttachThreadInput(current_tid, fg_tid, False)
        except Exception as e:
            plugin_logger.debug(f"设置前台窗口失败: {e}")

    def _active_window(self):
        """特殊模式下用专用窗口，否则主窗口。"""
        if (self.backend and self.backend.mode != "normal"
                and self.special_window and self.special_window.isVisible()):
            return self.special_window
        return self.window

    def _is_above_taskbar(self, hwnd=None):
        """判断窗口是否覆盖任务栏：须同时是前台窗口、WS_EX_TOPMOST、覆盖屏幕底部。"""
        if sys.platform != 'win32':
            return True
        try:
            user32 = ctypes.windll.user32
            if hwnd is None:
                win = self._active_window()
                if not win:
                    return False
                hwnd = int(win.winId())

            if user32.GetForegroundWindow() != hwnd:
                return False

            GWL_EXSTYLE = -20
            WS_EX_TOPMOST = 0x00000008
            if not (user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST):
                return False

            class RECT(ctypes.Structure):
                _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                            ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
            r = RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            screen = QGuiApplication.primaryScreen()
            if screen:
                geo = screen.geometry()
                if r.bottom < geo.y() + geo.height():
                    return False

            return True
        except Exception as e:
            plugin_logger.debug(f"检测任务栏层级失败: {e}")
            return True

    def _force_topmost(self):
        """强制置顶并设前台；特殊模式只操作专用窗口，避免主窗口盖住它。"""
        if not self.window or not self.backend:
            return
        if self.backend.mode == "normal":
            return
        if sys.platform != 'win32':
            return
        # 始终针对专用窗口（不因 isVisible 短暂 False 回退）
        if self.special_window:
            win = self.special_window
        else:
            win = self.window
        if not win:
            return
        try:
            if not (win.flags() & Qt.WindowStaysOnTopHint):
                win.setFlag(Qt.WindowStaysOnTopHint, True)
            if not (win.flags() & Qt.FramelessWindowHint):
                win.setFlag(Qt.FramelessWindowHint, True)
            hwnd = int(win.winId())
            HWND_TOPMOST = -1
            SWP_NOMOVE = 0x0002
            SWP_NOSIZE = 0x0001
            SWP_NOACTIVATE = 0x0010
            ctypes.windll.user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                                              SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
            win.raise_()
            # 保持前台，否则任务栏会浮在上层
            self._make_foreground_window(hwnd)
        except Exception as e:
            plugin_logger.debug(f"强制置顶失败: {e}")

    def _apply_topmost_all(self, topmost):
        """对主窗口与专用窗口应用/移除置顶；置顶须同时设前台。"""
        if sys.platform != 'win32':
            return
        wins = []
        if self.window:
            wins.append(self.window)
        if self.special_window and self.special_window.isVisible():
            wins.append(self.special_window)
        if not wins:
            return
        for win in wins:
            try:
                if topmost:
                    if not (win.flags() & Qt.WindowStaysOnTopHint):
                        win.setFlag(Qt.WindowStaysOnTopHint, True)
                    hwnd = int(win.winId())
                    HWND_TOPMOST = -1
                    SWP_NOMOVE = 0x0002
                    SWP_NOSIZE = 0x0001
                    # 不传 SWP_NOACTIVATE：需激活窗口
                    ctypes.windll.user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                                                      SWP_NOMOVE | SWP_NOSIZE)
                    win.raise_()
                    win.requestActivate()
                    self._make_foreground_window(int(win.winId()))
                else:
                    if self.backend and self.backend.mode != "normal":
                        continue
                    # 策略为始终置顶时不移除（QML flags 依赖）
                    if self.backend and self.backend.layerTopmost:
                        continue
                    if win.flags() & Qt.WindowStaysOnTopHint:
                        win.setFlag(Qt.WindowStaysOnTopHint, False)
                    hwnd = int(win.winId())
                    HWND_NOTOPMOST = -2
                    SWP_NOMOVE = 0x0002
                    SWP_NOSIZE = 0x0001
                    ctypes.windll.user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0,
                                                      SWP_NOMOVE | SWP_NOSIZE)
            except Exception as e:
                plugin_logger.debug(f"应用置顶失败: {e}")

    def _ensure_stroke_store(self):
        """确保笔迹存储就绪：优先恢复最近会话，无历史才新建。"""
        if self._stroke_store is None:
            self._stroke_store = StrokeStore(os.path.join(self.PATH, "data"))
        if not self._stroke_store.has_session:
            if self._stroke_store.open_latest():
                plugin_logger.info("已恢复最近笔迹会话: "
                                   + str(self._stroke_store.current_file()))
                return
            screen = QGuiApplication.primaryScreen()
            geo = screen.geometry() if screen else None
            dpr = float(screen.devicePixelRatio()) if screen else 1.0
            self._stroke_store.new_session((geo.width() if geo else 0),
                                           (geo.height() if geo else 0),
                                           dpr, self.backend.mode if self.backend else "")

    def _finish_pending_figure(self):
        """两阶段图形/多步多边形被打断时按默认逻辑补完提交，且不回退刚选的新工具。"""
        wb = self._wb_backend
        if wb is None:
            return
        try:
            wb.finishFocusStage()
        except Exception:
            plugin_logger.debug("两阶段图形收尾失败", exc_info=True)

    def _clear_shape_selection(self):
        """切页打断绘制后清掉形状选中态并回退工具。"""
        try:
            if self.backend is not None and self.backend.activeTool == 3:
                self.backend.finishShape()
        except Exception:
            plugin_logger.debug("切页后清理形状选中态失败", exc_info=True)

    def _prepare_special_window(self):
        """按钮按下即创建隐藏的专用全屏窗口（利用主窗口动画时间加载），动画完成后显示。"""
        if not self.backend or self.backend.mode == "normal":
            return
        if self.special_window or self.special_engine:
            return
        # 每次进入重置为“选择”，避免 UI 与后端工具状态不一致
        try:
            self.backend.setActiveTool(0)
        except Exception:
            pass
        try:
            self.backend.set_switching(True)
            engine = QQmlApplicationEngine()
            engine.rootContext().setContextProperty("lessonsBackend", self.backend)
            # 抑制特殊窗口首次展开动画，避免与主窗口重复
            engine.rootContext().setContextProperty("suppressExpandAnim", True)
            if self.settings_backend:
                engine.rootContext().setContextProperty("settingsBackend", self.settings_backend)
            # 笔迹后端须在 QML 加载前注册 context property / image provider
            try:
                self._ensure_stroke_store()
                screen = QGuiApplication.primaryScreen()
                geo = screen.geometry() if screen else None
                dpr = float(screen.devicePixelRatio()) if screen else 1.0
                sw = geo.width() if geo else 0
                sh = geo.height() if geo else 0
                wb = WhiteboardBackend()
                wb.set_store(self._stroke_store)
                wb.set_canvas_size(sw, sh)
                wb.set_screen_info(sw, sh, dpr, self.backend.mode)
                wb.set_pen_speed_map(
                    bool(self.settings_backend.getBool("pen_speed_pressure"))
                    if self.settings_backend else True,
                    self.settings_backend.getString("pen_speed_sensitivity")
                    if self.settings_backend else "standard",
                )
                # undo 上限须在 load_strokes 前设置，否则恢复撤销栈用旧上限
                wb.set_undo_limit(
                    self.settings_backend.getInt("undo_max_steps")
                    if self.settings_backend else _UNDO_DEFAULT_STEPS)
                wb.load_strokes(self._stroke_store.load_all())
                try:
                    wb.shapeFinished.connect(self.backend.finishShape)
                except Exception:
                    pass
                # 改选形状只发 lineStyleChanged（activeTool 不变），两处信号都要接收尾
                for _sig in (self.backend.activeToolChanged, self.backend.lineStyleChanged):
                    try:
                        _sig.connect(self._finish_pending_figure)
                    except Exception:
                        pass
                try:
                    wb.pageChanged.connect(self._clear_shape_selection)
                except Exception:
                    pass
                engine.rootContext().setContextProperty("whiteboardBackend", wb)
                engine.addImageProvider("whiteboard", WhiteboardImageProvider(wb))
                self._wb_backend = wb
            except Exception as e:
                plugin_logger.error(f"接线笔迹后端失败: {e}")
            try:
                for p in self.engine.importPathList():
                    engine.addImportPath(p)
            except Exception:
                pass
            self._ensure_engine_import_paths(engine)
            # 与主引擎一致注入 ThemeManager（保住主程序强调色）
            _inject_rin_theme_manager(engine)
            qml_path = os.path.join(self.PATH, "qml", "SpecialModeWindow.qml")
            engine.load(QUrl.fromLocalFile(qml_path))
            if not engine.rootObjects():
                plugin_logger.error("创建特殊模式窗口失败：无根对象")
                engine.deleteLater()
                self.backend.set_switching(False)
                return
            win = engine.rootObjects()[0]
            self.special_engine = engine
            self.special_window = win
            # 兜底：强制无边框工具窗口（QML flags 可能未即时生效）
            try:
                win.setFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
            except Exception:
                pass
            win.installEventFilter(self)
            plugin_logger.info("特殊模式专用窗口已创建（隐藏，等待主窗口动画完成）")
            # 兜底：动画完成信号未触发也显示专用窗口
            QTimer.singleShot(1500, self._on_special_animation_finished)
            QTimer.singleShot(3000, lambda: self.backend.set_switching(False))
        except Exception as e:
            plugin_logger.error(f"创建特殊模式窗口异常: {e}")
            self._destroy_special_window()
            self.backend.set_switching(False)

    def _on_special_animation_finished(self):
        """主窗口动画完成：直接显示专用窗口（主窗口保留其下，退出即时显露胶囊）。"""
        if not self.backend:
            return
        if self.backend.mode == "normal":
            self._destroy_special_window()
            return
        if not self.special_window:
            self.backend.set_switching(False)
            return
        try:
            # 不用 setWindowState(FullScreen)：Tool 窗口在 Windows 上不可靠
            self.special_window.setFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
            screen = QGuiApplication.primaryScreen()
            if screen:
                self.special_window.setGeometry(screen.geometry())
            self.special_window.show()
            self.special_window.raise_()
            self._force_topmost()
            self.backend.set_switching(False)
            plugin_logger.info("特殊模式专用窗口已显示（主窗口保留在其下方，可即时退出）")
        except Exception as e:
            plugin_logger.error(f"显示特殊模式窗口失败: {e}")
            self.backend.set_switching(False)

    def _destroy_special_window(self):
        if getattr(self, "_wb_backend", None):
            try:
                # 退出前补完未收尾图形并落盘，否则这笔丢失
                self._wb_backend.finishPendingDrawing()
            except Exception:
                plugin_logger.debug("退出模式前收尾失败", exc_info=True)
            try:
                self._wb_backend.deleteLater()
            except Exception:
                pass
            self._wb_backend = None
        if self.special_window:
            try:
                self.special_window.close()
                self.special_window.deleteLater()
            except Exception:
                pass
            self.special_window = None
        if self.special_engine:
            try:
                self.special_engine.deleteLater()
            except Exception:
                pass
            self.special_engine = None
        if self.backend:
            self.backend.set_switching(False)

    def _on_mode_changed(self):
        """模式切换：进入建专用全屏窗口保证置顶；退出即销毁显露胶囊。"""
        mode = self.backend.mode
        self._sync_hover_fade()
        if mode == "normal":
            # 清零 mask 引用计数（专用窗口销毁时浮层可能未配对释放）
            if self.backend:
                self.backend._mask_hide_refs = 0
                self.backend._anim_optimize_active = False
                self.backend._anim_optimize_timer.stop()
            self._destroy_special_window()
            self.window.setMask(QRegion())
            self._mask_enabled = False
            if self.backend:
                self.backend._update_layer_state()
            self._apply_layer_flags()
            # 退出特殊模式：按当前 hide.state 重算位置与 uiOpacity，避免停在贴边动画的 opacity=0
            if self.backend:
                self.backend.update_position()
            if self._cursor_hidden:
                self._active_window().setCursor(Qt.ArrowCursor)
                self._cursor_hidden = False
            self._cursor_timer.stop()
            # 等 400ms 平移动画后再恢复 mask，避免错误裁切
            QTimer.singleShot(450, self._enable_mask_and_update)
            self._sync_hide_visibility()
            self._sync_mini_auto_hide()
            # 主程序贴边显隐可能还在动画中：稍后再对齐一次，避免胶囊永久隐藏
            QTimer.singleShot(600, self._sync_hide_visibility)
        else:
            if self.backend:
                self.backend._mask_hide_refs = 0
                self.backend._anim_optimize_active = False
                self.backend._anim_optimize_timer.stop()
            # 贴边隐藏动画中切进特殊模式：取消延迟 hide，避免主窗口在特殊模式下被隐藏
            if self._hide_window_timer:
                try:
                    self._hide_window_timer.stop()
                    self._hide_window_timer.deleteLater()
                except Exception:
                    pass
                self._hide_window_timer = None
            if self.backend:
                self.backend.set_edge_hiding(False)
            # 特殊模式不缩放/不隐藏，清理迷你隐藏状态
            if self._mini_hide_timer:
                try:
                    self._mini_hide_timer.stop()
                    self._mini_hide_timer.deleteLater()
                except Exception:
                    pass
                self._mini_hide_timer = None
            self._mini_hidden = False
            # 白板↔熄屏切换时不要再 raise 主窗口，否则盖住专用窗口致工具栏闪烁；样式由 QML 更新。
            if self.special_window or self.special_engine:
                # 只顶专用窗口，防止主窗口 raise 到其上方
                if self.special_window and sys.platform == 'win32':
                    try:
                        hwnd = int(self.special_window.winId())
                        HWND_TOPMOST = -1
                        SWP_NOMOVE = 0x0002
                        SWP_NOSIZE = 0x0001
                        SWP_NOACTIVATE = 0x0010
                        ctypes.windll.user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                                                          SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
                        self.special_window.raise_()
                    except Exception as e:
                        plugin_logger.debug(f"模式切换保持专用窗口置顶失败: {e}")
                return
            # 首次进入：主窗口全屏过渡 + 准备专用窗口；贴边隐藏时先 show
            if self.window and not self.window.isVisible():
                self.window.show()
            self.window.setMask(QRegion())
            self._mask_enabled = True
            self.window.setFlag(Qt.FramelessWindowHint, True)
            self.window.setFlag(Qt.WindowStaysOnTopHint, True)
            self._last_mouse_pos = QCursor.pos()
            self._idle_seconds = 0
            self._cursor_hidden = False
            self.window.setCursor(Qt.ArrowCursor)
            self._cursor_timer.start(500)
            if sys.platform == 'win32':
                try:
                    hwnd = int(self.window.winId())
                    HWND_TOPMOST = -1
                    SWP_NOMOVE = 0x0002
                    SWP_NOSIZE = 0x0001
                    ctypes.windll.user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                                                      SWP_NOMOVE | SWP_NOSIZE)
                except Exception as e:
                    plugin_logger.debug(f"强制置顶失败: {e}")
            self.window.raise_()
            # QQuickWindow 无 activateWindow()，须 requestActivate()，否则 AttributeError
            self.window.requestActivate()
            self._make_foreground_window(int(self.window.winId()))

            # 过渡完成后再次强制置顶，确保覆盖任务栏
            QTimer.singleShot(400, self._force_topmost)
            QTimer.singleShot(1200, self._force_topmost)

            self._prepare_special_window()

    @Slot()
    def openSettingsDialog(self):
        """打开设置对话框（主引擎内 SettingsDialog 的 openDialog()）。"""
        try:
            dlg = None
            if self.window is not None:
                dlg = self.window.findChild(QObject, "pluginSettingsDialog")
            if dlg is None:
                plugin_logger.debug("设置对话框未找到（窗口未就绪）")
                return
            # 胶囊隐藏时主窗口已 hide；先显示主窗口，QML 随后打开对话框
            self._ensure_window_visible_for_settings()
            QMetaObject.invokeMethod(dlg, "openDialog", Qt.QueuedConnection)
        except Exception as e:
            plugin_logger.debug(f"打开设置对话框失败: {e}")

    def on_unload(self):
        # 先打印再释放日志句柄，否则写不进文件
        plugin_logger.info("今日课程插件卸载")
        try:
            ui = getattr(self.api, "ui", None)
            path = getattr(self, "_settings_entry_path", None)
            if ui is not None and path and hasattr(ui, "unregister_settings_page"):
                ui.unregister_settings_page(path)
        except Exception:
            pass
        self._remove_logging()

        self._destroy_special_window()
        if self.window:
            try:
                self.window.removeEventFilter(self)
            except Exception:
                pass
        # 每笔已增量落盘，此处仅提交并释放句柄
        if self._stroke_store:
            try:
                self._stroke_store.close()
            except Exception:
                pass
            self._stroke_store = None
        if self._cursor_timer:
            self._cursor_timer.stop()
            self._cursor_timer.deleteLater()
        if self._scroll_timer:
            self._scroll_timer.stop()
            self._scroll_timer.deleteLater()
        if self._width_timer:
            self._width_timer.stop()
            self._width_timer.deleteLater()
        if self._ui_fade_timeout_timer:
            try:
                self._ui_fade_timeout_timer.stop()
                self._ui_fade_timeout_timer.deleteLater()
            except Exception:
                pass
        if self.backend:
            try:
                self.backend._anim_optimize_timer.stop()
            except Exception:
                pass
        if self._configs:
            try:
                self._configs.configChanged.disconnect(self._on_config_changed)
            except:
                pass
        if self.backend:
            try:
                self.backend.layerChanged.disconnect(self._on_layer_changed)
            except:
                pass
            try:
                self.backend.hoverFadeChanged.disconnect(self._sync_hover_fade)
            except:
                pass
        if self.settings_backend:
            try:
                self.settings_backend.settingsChanged.disconnect(self._on_plugin_settings_changed)
            except:
                pass
        if self._layer_timer:
            self._layer_timer.stop()
            self._layer_timer.deleteLater()
        if self._theme_timer:
            self._theme_timer.stop()
            self._theme_timer.deleteLater()
        if self._hide_window_timer:
            try:
                self._hide_window_timer.stop()
            except Exception:
                pass
        if self._mini_hide_timer:
            try:
                self._mini_hide_timer.stop()
                self._mini_hide_timer.deleteLater()
            except Exception:
                pass
        if self._hover_timer is not None:
            try:
                self._hover_timer.stop()
                self._hover_timer.deleteLater()
                self._hover_timer = None
            except Exception:
                pass
        self._disable_hover_input()
        if self.ui_loader:
            try:
                self.ui_loader.xChanged.disconnect(self._update_mask)
                self.ui_loader.yChanged.disconnect(self._update_mask)
                self.ui_loader.widthChanged.disconnect(self._update_mask)
                self.ui_loader.heightChanged.disconnect(self._update_mask)
            except:
                pass
        # 断开信号，避免卸载后回调/强引用导致无法释放
        try:
            self.api.runtime.updated.disconnect(self.on_runtime_updated)
        except Exception:
            pass
        try:
            self.api.theme.changed.disconnect(self.on_theme_changed)
        except Exception:
            pass
        if _HAS_RIN_THEME:
            try:
                RinThemeManager().themeChanged.disconnect(self._on_rin_theme_changed)
            except Exception:
                pass
        if self.backend:
            try:
                self.backend.modeChanged.disconnect(self._on_mode_changed)
            except Exception:
                pass
            try:
                self.backend.positionChanged.disconnect(self._update_mask)
            except Exception:
                pass
            try:
                self.backend.widthChanged.disconnect(self._update_mask)
            except Exception:
                pass
        if self.window:
            self.window.close()
            self.window.deleteLater()
            self.window = None
        if self.engine:
            self.engine.deleteLater()
            self.engine = None
        if self.settings_backend:
            try:
                self.settings_backend.deleteLater()
            except Exception:
                pass
            self.settings_backend = None
        if self.backend:
            try:
                self.backend.deleteLater()
            except Exception:
                pass
            self.backend = None
        # 主程序无注销接口，手动清理注册表
        try:
            from src.core.plugin.bridge import PluginBackendBridge
            PluginBackendBridge._registry.pop(self.meta.get("id"), None)
        except Exception:
            pass
        try:
            super().on_unload()
        except Exception:
            pass

    def on_runtime_updated(self):
        if self.backend:
            self.backend.update_lessons()

    def on_theme_changed(self, theme_id):
        plugin_logger.debug(f"on_theme_changed 被调用，传入 theme_id: {theme_id}")
        # 主题包切换：同步深浅色与强调色（meta.color）
        if _HAS_RIN_THEME:
            if self.backend:
                self.backend.set_theme_accent(_rin_theme_color())
            try:
                is_dark = (RinThemeManager().get_theme() == "Dark")
                if is_dark != self.is_dark_theme:
                    self.is_dark_theme = is_dark
                    if self.backend:
                        self.backend.set_dark_theme(is_dark)
            except Exception:
                pass

    def _update_subjects_map(self):
        entries = self.api.runtime.current_day_entries
        if not entries:
            self._subjects_map = {}
            self._subjects_name_map = {}
            return

        subjects = []
        try:
            schedule = self.api._app.schedule_manager.schedule
            if schedule and hasattr(schedule, 'subjects'):
                subjects = schedule.subjects
        except Exception:
            pass

        if subjects:
            self._subjects_map = {}
            self._subjects_name_map = {}
            for subj in subjects:
                abbr = subj.simplifiedName or (subj.name[0] if subj.name else "?")
                self._subjects_map[subj.id] = abbr
                self._subjects_name_map[subj.id] = subj.name
        else:
            self._subjects_map = {}
            self._subjects_name_map = {}

    def _get_entry_abbr(self, entry):
        subject_id = entry.get("subjectId")
        if subject_id and subject_id in self._subjects_map:
            return self._subjects_map[subject_id]

        title = entry.get("title", "")
        if title:
            return title[0] if title else "?"

        entry_type = entry.get("type", "")
        if entry_type == "break":
            return "休"
        elif entry_type == "activity":
            return "活"
        elif entry_type == "preparation":
            return "预"
        else:
            return "?"
