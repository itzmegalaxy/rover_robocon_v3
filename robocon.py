import time
from machine import *
from micropython import const
from rover import *

# ==================================================
# ================= PID LINE FOLLOW =================
# ==================================================

class _LinePID:
    def __init__(self):
        self.kp = 0
        self.ki = 0
        self.kd = 0
        self.i = 0
        self.last = 0

    def set(self, kp, ki, kd):
        self.kp = kp
        self.ki = ki
        self.kd = kd
        self.i = 0
        self.last = 0

    def enabled(self):
        return not (self.kp == 0 and self.ki == 0 and self.kd == 0)

    def compute(self, e):
        self.i += e
        d = e - self.last
        self.last = e
        return self.kp * e + self.ki * self.i + self.kd * d


_line_pid = _LinePID()

# trọng số cho 4 sensor line (digital)
_LINE_WEIGHT = (-3, -1, 1, 3)

def _calc_line_error(now):
    s = now[0] + now[1] + now[2] + now[3]
    if s == 0:
        return None
    return (
        now[0] * _LINE_WEIGHT[0] +
        now[1] * _LINE_WEIGHT[1] +
        now[2] * _LINE_WEIGHT[2] +
        now[3] * _LINE_WEIGHT[3]
    ) / s

def set_line_pid(kp=25, ki=0, kd=8):
    """
    kp = ki = kd = 0  -> dùng thuật toán ratio cũ
    PID != 0          -> dùng PID
    """
    _line_pid.set(kp, ki, kd)

# ==================================================
# ================== CONSTANT ======================
# ==================================================

STOP = const(0)
BRAKE = const(1)

DIR_CENTER = const(0)
DIR_LEFT = const(1)
DIR_RIGHT = const(2)
DIR_STRONG_LEFT = const(3)
DIR_STRONG_RIGHT = const(4)
DIR_CROSS_LEFT = const(5)
DIR_CROSS_RIGHT = const(6)
DIR_NO_LINE = const(7)
DIR_CROSS_LINE = const(8)

# ==================================================
# ================== GLOBAL ========================
# ==================================================

m_dir = -1
last_dir = -1
dir_count = 0

robocon_servos = {}
robocon_servos_pos = {}
robocon_servos_limits = {}

# ==================================================
# ================= CORE CONTROL ===================
# ==================================================

def stop_rover(then=STOP):
    if then == STOP:
        rover.stop()
    elif then == BRAKE:
        rover.ina1.duty(1023)
        rover.ina2.duty(1023)
        rover.inb1.duty(1023)
        rover.inb2.duty(1023)
        time.sleep_ms(150)
        rover.stop()

# ==================================================
# ================= LINE FOLLOW ====================
# ==================================================

def follow_line(speed, now=None, backward=True):
    global m_dir, last_dir, dir_count

    if now is None:
        now = rover.read_line_sensors()

    # ---------------- PID MODE ----------------
    if _line_pid.enabled() and now != (0, 0, 0, 0):
        err = _calc_line_error(now)
        if err is not None:
            steer = _line_pid.compute(err)
            rover.set_wheel_speed(
                speed + steer,
                speed - steer
            )
            return
    # ------------- END PID MODE ---------------

    ratio = [1, 1]

    if now == (0, 0, 0, 0):
        m_dir = DIR_NO_LINE
        if backward:
            rover.backward(speed)
        return

    elif now == (1, 1, 1, 1):
        m_dir = DIR_CROSS_LINE

    elif (now[1], now[2]) == (1, 1):
        m_dir = DIR_CENTER
        ratio = [1, 1] if last_dir == DIR_CENTER else [0.75, 0.75]
        dir_count = 0

    elif now == (0, 1, 0, 0):
        m_dir = DIR_RIGHT
        ratio = [0.5, 1]

    elif now == (0, 0, 1, 0):
        m_dir = DIR_LEFT
        ratio = [1, 0.5]

    elif now in [(1, 1, 0, 0), (1, 1, 1, 0)]:
        m_dir = DIR_STRONG_RIGHT
        ratio = [0, 1]

    elif now in [(0, 0, 1, 1), (0, 1, 1, 1)]:
        m_dir = DIR_STRONG_LEFT
        ratio = [1, 0]

    elif now == (1, 0, 0, 0):
        m_dir = DIR_CROSS_LEFT
        ratio = [-0.75, 0.75]

    elif now == (0, 0, 0, 1):
        m_dir = DIR_CROSS_RIGHT
        ratio = [0.75, -0.75]

    else:
        m_dir = DIR_CENTER
        ratio = [1, 1]
        dir_count = 0

    if m_dir == last_dir:
        dir_count += 1
    else:
        dir_count = 0

    last_dir = m_dir

    rover.set_wheel_speed(
        (speed + dir_count) * ratio[0],
        (speed + dir_count) * ratio[1]
    )

# ==================================================
# ============ FOLLOW UNTIL FUNCTIONS ==============
# ==================================================

def follow_line_until_end(speed, timeout=10000, then=STOP):
    global m_dir, dir_count
    m_dir = -1
    dir_count = 0
    start = time.ticks_ms()

    while time.ticks_ms() - start < timeout:
        follow_line(speed, rover.read_line_sensors(), False)
        if m_dir == DIR_NO_LINE and dir_count >= 3:
            break
        time.sleep_ms(10)

    stop_rover(then)

def follow_line_until_cross(speed, timeout=10000, then=STOP):
    global m_dir, dir_count
    m_dir = -1
    dir_count = 0
    start = time.ticks_ms()
    status = 0

    while time.ticks_ms() - start < timeout:
        follow_line(speed, rover.read_line_sensors())
        if m_dir != DIR_CROSS_LINE:
            status = 1
        elif status == 1 and dir_count >= 2:
            break
        time.sleep_ms(10)

    rover.forward(speed, 0.1)
    stop_rover(then)

# ==================================================
# ================= SERVO ==========================
# ==================================================

def servo_write(pin, value):
    value = max(0, min(180, value))
    if pin not in robocon_servos:
        robocon_servos[pin] = PWM(Pin(pin), freq=50)
        robocon_servos_limits[pin] = (0, 180)

    lo, hi = robocon_servos_limits[pin]
    value = max(lo, min(hi, value))
    duty = 25 + int((value / 180) * 100)
    robocon_servos[pin].duty(duty)
    robocon_servos_pos[pin] = value

def set_servo_limit(pin, min, max):
    robocon_servos_limits[pin] = (min, max)
