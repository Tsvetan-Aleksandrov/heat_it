import asyncio
import math
import random
import sys
import array

import pygame

pygame.init()
try:
    pygame.mixer.init(frequency=22050, size=-16, channels=1)
except pygame.error:
    pass

WIDTH, HEIGHT = 1220, 780
MIN_WIDTH, MIN_HEIGHT = 900, 620
FULLSCREEN = False
SCREEN = pygame.display.set_mode((WIDTH, HEIGHT), pygame.RESIZABLE)


def set_window_size(width, height, fullscreen=None):
    """Resize the game window or toggle fullscreen."""
    global WIDTH, HEIGHT, SCREEN, FULLSCREEN
    if fullscreen is not None:
        FULLSCREEN = fullscreen
    if FULLSCREEN:
        SCREEN = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        WIDTH, HEIGHT = SCREEN.get_size()
    else:
        WIDTH = max(MIN_WIDTH, int(width))
        HEIGHT = max(MIN_HEIGHT, int(height))
        SCREEN = pygame.display.set_mode((WIDTH, HEIGHT), pygame.RESIZABLE)
pygame.display.set_caption("Heat It")
CLOCK = pygame.time.Clock()
FPS = 60

BG = (248, 246, 240)
WHITE = (255, 255, 255)
BLACK = (20, 20, 25)
GRAY = (135, 135, 145)
LIGHT_GRAY = (220, 220, 225)
PURPLE = (75, 20, 100)
BLUE = (25, 90, 210)
ORANGE = (235, 112, 35)
RED = (210, 55, 55)
GREEN = (40, 145, 80)
ICE = (95, 185, 235)
SOLID_COLOR = (125, 90, 210)
LIQUID_COLOR = (35, 130, 220)
GAS_COLOR = (230, 125, 40)

FONT = pygame.font.SysFont("arial", 20)
SMALL = pygame.font.SysFont("arial", 16)
BIG = pygame.font.SysFont("arial", 32, bold=True)
TITLE = pygame.font.SysFont("arial", 42, bold=True)


def clamp(x, a, b):
    return max(a, min(b, x))


def lerp(a, b, t):
    return a + (b - a) * clamp(t, 0.0, 1.0)


def color_lerp(c1, c2, t):
    return tuple(int(lerp(c1[i], c2[i], t)) for i in range(3))


def round_nearest_10(x):
    return max(10, int(round(x / 10.0) * 10))


def nice_tick_step(max_value, target_ticks=5):
    """Return a readable tick interval that is a multiple of 10."""
    if max_value <= 0:
        return 10
    raw = max_value / max(1, target_ticks)
    step = max(10, int(math.ceil(raw / 10.0) * 10))
    return step


def c_to_k(temp_c):
    return max(1.0, temp_c + 273.15)


def draw_text(surface, text, x, y, font=FONT, color=BLACK, center=False):
    img = font.render(str(text), True, color)
    rect = img.get_rect()
    if center:
        rect.center = (x, y)
    else:
        rect.topleft = (x, y)
    surface.blit(img, rect)
    return rect


def make_beep():
    if not pygame.mixer.get_init():
        return None
    rate = 22050
    dur = 0.16
    freq = 560
    samples = array.array("h")
    for i in range(int(rate * dur)):
        samples.append(int(12000 * math.sin(2 * math.pi * freq * i / rate)))
    try:
        return pygame.mixer.Sound(buffer=samples)
    except pygame.error:
        return None


BEEP = make_beep()


class TextInput:
    def __init__(self, label, value, rect, allow_negative=False):
        self.label = label
        self.text = str(value)
        self.rect = pygame.Rect(rect)
        self.active = False
        self.allow_negative = allow_negative

    def handle_event(self, event):
        if event.type == pygame.MOUSEBUTTONDOWN:
            self.active = self.rect.collidepoint(event.pos)
        elif event.type == pygame.KEYDOWN and self.active:
            if event.key in (pygame.K_LEFT, pygame.K_RIGHT):
                return
            if event.key == pygame.K_BACKSPACE:
                self.text = self.text[:-1]
            elif event.key in (pygame.K_RETURN, pygame.K_TAB):
                self.active = False
            else:
                ch = event.unicode
                valid = ch.isdigit() or ch == "." or (self.allow_negative and ch == "-" and not self.text)
                if valid and len(self.text) < 14:
                    self.text += ch

    def value(self, default=0.0):
        try:
            return float(self.text)
        except ValueError:
            return default

    def draw(self, surface):
        draw_text(surface, self.label, self.rect.x, self.rect.y - 24, SMALL)
        pygame.draw.rect(surface, WHITE, self.rect, border_radius=6)
        pygame.draw.rect(surface, ORANGE if self.active else GRAY, self.rect, 2, border_radius=6)
        text_img = FONT.render(self.text, True, BLACK)
        surface.blit(text_img, (self.rect.x + 8, self.rect.y + 7))
        if self.active and (pygame.time.get_ticks() // 500) % 2 == 0:
            cursor_x = self.rect.x + 10 + text_img.get_width()
            cursor_y1 = self.rect.y + 7
            cursor_y2 = self.rect.y + self.rect.height - 7
            pygame.draw.line(surface, BLACK, (cursor_x, cursor_y1), (cursor_x, cursor_y2), 2)


class Button:
    def __init__(self, text, rect, color, text_color=BLACK):
        self.text = text
        self.rect = pygame.Rect(rect)
        self.color = color
        self.text_color = text_color

    def clicked(self, event):
        return event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and self.rect.collidepoint(event.pos)

    def draw(self, surface):
        pygame.draw.rect(surface, self.color, self.rect, border_radius=12)
        pygame.draw.rect(surface, BLACK, self.rect, 2, border_radius=12)
        draw_text(surface, self.text, self.rect.centerx, self.rect.centery, BIG, self.text_color, center=True)


class ParticleBox:
    """Visual molecular dynamics model.

    - Boundaries are hard walls, not periodic boundaries.
    - Integration uses a velocity-Verlet style update.
    - Liquid particles use softened 6-12 Lennard-Jones interactions plus gravity.
    - Gas particles use weaker interactions and no gravity.
    - On melting/boiling plateaus, a gentle thermostat keeps the average particle speed
      approximately constant because temperature is constant during a phase change.
    """
    def __init__(self):
        self.w, self.h = 238, 300
        self.n = 20
        self.radius = 7
        self.particles = []
        self.equilibrium = []
        self.init_hex()

    def init_hex(self):
        self.particles.clear()
        self.equilibrium.clear()
        dx = 25
        dy = 20
        start_x = 48
        start_y = self.h - 34
        count = 0
        for row in range(4):
            for col in range(5):
                if count >= self.n:
                    break
                x = start_x + col * dx + (row % 2) * dx * 0.5
                y = start_y - row * dy
                self.equilibrium.append((x, y))
                self.particles.append({
                    "x": x,
                    "y": y,
                    "vx": random.uniform(-12, 12),
                    "vy": random.uniform(-12, 12),
                    "state": "solid",
                })
                count += 1

    def wall_collide(self, p, gas=False):
        r = self.radius
        loss = 0.86 if gas else 0.58
        if p["x"] < r:
            p["x"] = r + 0.5
            p["vx"] = abs(p["vx"]) * loss
            p["vy"] += random.uniform(-5, 5)
        if p["x"] > self.w - r:
            p["x"] = self.w - r - 0.5
            p["vx"] = -abs(p["vx"]) * loss
            p["vy"] += random.uniform(-5, 5)
        if p["y"] < r:
            p["y"] = r + 0.5
            p["vy"] = abs(p["vy"]) * loss
            p["vx"] += random.uniform(-5, 5)
        if p["y"] > self.h - r:
            p["y"] = self.h - r - 0.5
            p["vy"] = -abs(p["vy"]) * (0.42 if not gas else 0.86)
            p["vx"] += random.uniform(-8, 8)

    def apply_average_speed(self, indices, target_speed, gentle=True):
        if not indices:
            return
        speeds = [math.hypot(self.particles[i]["vx"], self.particles[i]["vy"]) for i in indices]
        avg = sum(speeds) / len(speeds)
        if avg < 1e-6:
            for i in indices:
                a = random.uniform(0, 2 * math.pi)
                self.particles[i]["vx"] = math.cos(a) * target_speed
                self.particles[i]["vy"] = math.sin(a) * target_speed
            return
        scale = target_speed / avg
        if gentle:
            scale = clamp(scale, 0.95, 1.05)
        for i in indices:
            p = self.particles[i]
            p["vx"] *= scale
            p["vy"] *= scale
            speed = math.hypot(p["vx"], p["vy"])
            if speed > target_speed * 1.9:
                cap = target_speed * 1.9 / speed
                p["vx"] *= cap
                p["vy"] *= cap
            elif speed < target_speed * 0.20:
                a = random.uniform(0, 2 * math.pi)
                p["vx"] += math.cos(a) * target_speed * 0.20
                p["vy"] += math.sin(a) * target_speed * 0.20

    def update(self, dt, phase, solid_heat_frac, melt_frac, liquid_heat_frac, boil_frac, gas_heat_frac=0.0):
        # Decide particle states. Indices near the top/right leave the solid first.
        liquid_count = int(round(clamp(melt_frac, 0, 1) * self.n))
        gas_count = int(round(clamp(boil_frac, 0, 1) * self.n))
        # Melt from the bottom layer upward. The initial hex layout is row-major,
        # so low indices are the bottom rows. This makes detachment visibly start
        # from the lower edge of the solid cluster.
        liquid_indices = set(range(0, liquid_count)) if liquid_count else set()
        # During boiling, detach from the top of the liquid first.
        gas_indices = set(range(self.n - gas_count, self.n)) if gas_count else set()

        for i, p in enumerate(self.particles):
            old = p["state"]
            if i in gas_indices:
                p["state"] = "gas"
            elif i in liquid_indices or phase in ("liquid", "boiling", "gas"):
                p["state"] = "liquid"
            else:
                p["state"] = "solid"

            if old != p["state"]:
                if p["state"] == "liquid":
                    a = random.uniform(0, 2 * math.pi)
                    speed = 42.0
                    p["vx"] = math.cos(a) * speed
                    p["vy"] = math.sin(a) * speed
                elif p["state"] == "gas":
                    a = random.uniform(0, 2 * math.pi)
                    speed = 60.0
                    p["vx"] = math.cos(a) * speed
                    p["vy"] = math.sin(a) * speed

        vib_amp = lerp(1.0, 7.5, solid_heat_frac)
        vib_freq = lerp(12.0, 34.0, solid_heat_frac)

        mobile = [i for i, p in enumerate(self.particles) if p["state"] in ("liquid", "gas")]
        forces = {}
        for i in mobile:
            p = self.particles[i]
            if p["state"] == "gas":
                forces[i] = [0.0, 0.0]  # ignore gravity for gas
            else:
                forces[i] = [0.0, 105.0]  # gravity keeps liquid near bottom

        # Softened Lennard-Jones 6-12 potential.
        sigma = 15.0
        max_force = 900.0
        for a_i in range(len(mobile)):
            i = mobile[a_i]
            pi = self.particles[i]
            for j in mobile[a_i + 1:]:
                pj = self.particles[j]
                dx = pi["x"] - pj["x"]
                dy = pi["y"] - pj["y"]
                r2 = max(dx * dx + dy * dy, 100.0)
                r = math.sqrt(r2)
                if r < 68:
                    eps = 260.0
                    if pi["state"] == "gas" or pj["state"] == "gas":
                        eps = 75.0
                    sr = sigma / r
                    sr6 = sr ** 6
                    sr12 = sr6 ** 2
                    fmag = 24 * eps * (2 * sr12 - sr6) / r2
                    fmag = clamp(fmag, -max_force, max_force)
                    fx = fmag * dx
                    fy = fmag * dy
                    forces[i][0] += fx
                    forces[i][1] += fy
                    forces[j][0] -= fx
                    forces[j][1] -= fy

        for i, p in enumerate(self.particles):
            if p["state"] == "solid":
                ex, ey = self.equilibrium[i]
                phase_angle = pygame.time.get_ticks() * 0.001 * vib_freq + i * 0.9
                p["x"] = ex + math.sin(phase_angle) * vib_amp * 0.55 + math.cos(phase_angle * 0.63) * vib_amp * 0.35
                p["y"] = ey + math.cos(phase_angle) * vib_amp * 0.45
                p["vx"] = math.cos(phase_angle) * 42.0
                p["vy"] = math.sin(phase_angle) * 42.0
                continue

            ax, ay = forces[i]
            p["vx"] += 0.5 * ax * dt
            p["vy"] += 0.5 * ay * dt
            p["x"] += p["vx"] * dt
            p["y"] += p["vy"] * dt
            p["vx"] += 0.5 * ax * dt
            p["vy"] += 0.5 * ay * dt
            p["vx"] *= 0.986 if p["state"] == "liquid" else 0.998
            p["vy"] *= 0.986 if p["state"] == "liquid" else 0.998
            self.wall_collide(p, gas=(p["state"] == "gas"))

        # Thermostats / speed models.
        all_indices = list(range(self.n))
        liquid_mobile = [i for i, p in enumerate(self.particles) if p["state"] == "liquid"]
        gas_mobile = [i for i, p in enumerate(self.particles) if p["state"] == "gas"]

        if phase == "melting":
            # Temperature is constant at T_melting: solid and liquid have same average speed.
            self.apply_average_speed(all_indices, 42.0, gentle=True)
        elif phase == "liquid":
            # Average speed proportional to T^(2/3), with T in Kelvin.
            # The normalized visual target makes faster motion clearly visible.
            target = 42.0 * ((1.0 + 0.85 * liquid_heat_frac) ** (2.0 / 3.0))
            self.apply_average_speed(liquid_mobile, target, gentle=True)
        elif phase == "boiling":
            # Temperature is constant at T_boiling: liquid and gas have same average speed.
            self.apply_average_speed(liquid_mobile + gas_mobile, 60.0, gentle=True)
        elif phase == "gas":
            # Gas speed is proportional to T^(2/3), with T in Kelvin.
            # The normalized visual target makes a 50 C change visibly faster.
            target = 60.0 * ((1.0 + 0.90 * gas_heat_frac) ** (2.0 / 3.0))
            self.apply_average_speed(gas_mobile, target, gentle=True)

    def draw(self, surface, x, y):
        box = pygame.Rect(int(x), int(y), self.w, self.h)
        pygame.draw.rect(surface, (252, 252, 255), box, border_radius=6)
        pygame.draw.rect(surface, BLACK, box, 2, border_radius=6)
        
        for p in self.particles:
            if p["state"] == "gas":
                color = GAS_COLOR
            elif p["state"] == "liquid":
                color = LIQUID_COLOR
            else:
                color = SOLID_COLOR
            center = (box.x + int(p["x"]), box.y + int(p["y"]))
            pygame.draw.circle(surface, color, center, self.radius)
            pygame.draw.circle(surface, BLACK, center, self.radius, 1)


class Game:
    def refresh_layout(self):
        self.plot_rect = pygame.Rect(115, 78, max(520, WIDTH - 395), max(320, HEIGHT - 245))
        self.add_input.rect.topleft = (WIDTH - 345, HEIGHT - 100)
        self.add_btn.rect.topleft = (WIDTH - 190, HEIGHT - 120)
        self.remove_input.rect.topleft = (205, HEIGHT - 100)
        self.remove_btn.rect.topleft = (95, HEIGHT - 120)
        self.menu_btn.rect.topleft = (WIDTH - 160, 20)
        self.full_btn.rect.topleft = (WIDTH - 310, 20)
        
    def __init__(self, params):
        self.Tm = params["T_melting"]
        self.Tb = params["T_boiling"]
        self.cs = params["c_solid"]
        self.cl = params["c_liquid"]
        self.cg = params["c_gas"]
        self.Hfus = params["H_fus"]
        self.Hvap = params["H_vap"]
        self.m = params["m"]

        self.Tmin = max(self.Tm - 100.0, -270.0)
        self.T = self.Tmin
        self.q_total = 0.0

        self.q_melt_start = self.m * self.cs * (self.Tm - self.Tmin)
        self.q_melt_end = self.q_melt_start + self.m * self.Hfus
        self.q_boil_start = self.q_melt_end + self.m * self.cl * (self.Tb - self.Tm)
        self.q_boil_end = self.q_boil_start + self.m * self.Hvap
        self.q_gas_end = self.q_boil_end + self.m * self.cg * 100.0

        self.axis_numbers_visible = False
        self.x_max = max(self.q_melt_end, 1.0)
        self.y_min = self.Tmin
        self.y_max = self.Tm

        self.step_max = round_nearest_10(self.m * self.Hfus / 2.0)
        self.add_input = TextInput("heat added each click, J", "100", (875, 680, 145, 38))
        self.remove_input = TextInput("heat removed each click, J", "-100", (205, 680, 145, 38), allow_negative=True)
        self.add_btn = Button("🔥", (1030, 660, 92, 70), ORANGE)
        self.remove_btn = Button("🧊", (95, 660, 92, 70), ICE)
        self.menu_btn = Button("Menu", (1060, 20, 120, 42), LIGHT_GRAY)
        self.full_btn = Button("Full", (910, 20, 120, 42), LIGHT_GRAY)
        
        self.plot_rect = pygame.Rect(115, 78, 825, 535)
        self.trace = [(0.0, self.Tmin)]
        self.warning = ""
        self.warning_timer = 0
        self.box = ParticleBox()
        self.refresh_layout()

    def phase_for_q(self, q=None):
        if q is None:
            q = self.q_total
        if q < self.q_melt_start - 1e-6:
            return "solid"
        if q < self.q_melt_end - 1e-6:
            return "melting"
        if q < self.q_boil_start - 1e-6:
            return "liquid"
        if q < self.q_boil_end - 1e-6:
            return "boiling"
        return "gas"

    def T_from_q(self, q):
        if q <= self.q_melt_start:
            return self.Tmin + q / (self.m * self.cs)
        if q <= self.q_melt_end:
            return self.Tm
        if q <= self.q_boil_start:
            return self.Tm + (q - self.q_melt_end) / (self.m * self.cl)
        if q <= self.q_boil_end:
            return self.Tb
        return self.Tb + (q - self.q_boil_end) / (self.m * self.cg)

    def q_to_x(self, q):
        return self.plot_rect.left + (q / max(1.0, self.x_max)) * self.plot_rect.width

    def T_to_y(self, T):
        return self.plot_rect.bottom - ((T - self.y_min) / max(1e-9, self.y_max - self.y_min)) * self.plot_rect.height

    def set_warning(self, msg):
        self.warning = msg
        self.warning_timer = 160
        if BEEP:
            BEEP.play()

    def heat_step(self, box, sign):
        val = abs(box.value(100 * sign))
        max_allowed = self.m * self.Hfus / 2.0
        if val > max_allowed:
            self.set_warning(f"Step size should not be greater than m.H_fus/2 = {max_allowed:g} J")
            return None
        val = max(1, val)
        return sign * val

    def update_axis_scale(self):
        if not self.axis_numbers_visible:
            return
        if self.q_total <= self.q_melt_end:
            self.x_max = self.q_melt_end
            self.y_max = self.Tm
        elif self.q_total <= self.q_boil_start:
            self.x_max = self.q_boil_start
            self.y_max = self.Tb
        elif self.q_total <= self.q_boil_end:
            self.x_max = self.q_boil_end
            self.y_max = self.Tb
        else:
            # Fifth segment: gas heating up to Tmaximum = T_boiling + 100 C.
            self.x_max = self.q_gas_end
            self.y_max = self.Tb + 100.0

    def add_trace_point(self, q):
        q = max(0.0, q)
        self.trace.append((q, self.T_from_q(q)))

    def apply_heat(self, dq):
        if dq > 0:
            self.axis_numbers_visible = True

        new_q = self.q_total + dq
        if new_q < 0:
            self.set_warning("Removing heat should not result in T < Tminimum")
            return
        if new_q > self.q_gas_end:
            self.set_warning("Adding heat should not result in T > Tmaximum")
            return

        # Add boundary points whenever a click crosses a segment boundary.
        old_q = self.q_total
        boundaries = [self.q_melt_start, self.q_melt_end, self.q_boil_start, self.q_boil_end]
        crossed = []
        if dq > 0:
            crossed = [b for b in boundaries if old_q < b < new_q]
        elif dq < 0:
            crossed = [b for b in reversed(boundaries) if new_q < b < old_q]
        for b in crossed:
            self.add_trace_point(b)

        self.q_total = new_q
        self.T = self.T_from_q(self.q_total)
        self.trace.append((self.q_total, self.T))
        self.update_axis_scale()

    def handle_event(self, event):
        self.add_input.handle_event(event)
        self.remove_input.handle_event(event)
        if event.type == pygame.KEYDOWN and event.key in (pygame.K_EQUALS, pygame.K_PLUS):
            if not FULLSCREEN:
                set_window_size(WIDTH + 120, HEIGHT + 80)
                self.refresh_layout()
        if event.type == pygame.KEYDOWN and event.key in (pygame.K_MINUS, pygame.K_UNDERSCORE):
            if not FULLSCREEN:
                set_window_size(WIDTH - 120, HEIGHT - 80)
                self.refresh_layout()
        if event.type == pygame.KEYDOWN and event.key == pygame.K_f:
            set_window_size(WIDTH, HEIGHT, fullscreen=not FULLSCREEN)
            self.refresh_layout()
        if event.type == pygame.VIDEORESIZE:
            if not FULLSCREEN:
                set_window_size(event.w, event.h, fullscreen=False)
                self.refresh_layout()
        if event.type == pygame.KEYDOWN and event.key == pygame.K_RIGHT:
            step = self.heat_step(self.add_input, +1)
            if step is not None:
                self.apply_heat(step)
        if event.type == pygame.KEYDOWN and event.key == pygame.K_LEFT:
            step = self.heat_step(self.remove_input, -1)
            if step is not None:
                self.apply_heat(step)
        if self.add_btn.clicked(event):
            step = self.heat_step(self.add_input, +1)
            if step is not None:
                self.apply_heat(step)
        if self.remove_btn.clicked(event):
            step = self.heat_step(self.remove_input, -1)
            if step is not None:
                self.apply_heat(step)
        if self.full_btn.clicked(event):
            set_window_size(WIDTH, HEIGHT, fullscreen=not FULLSCREEN)
            self.refresh_layout()
        if self.menu_btn.clicked(event):
            return "menu"
        return None

    def draw_axes(self, surface):
        r = self.plot_rect
        pygame.draw.rect(surface, BG, r)
        pygame.draw.line(surface, BLACK, (r.left, r.bottom), (r.right, r.bottom), 3)
        pygame.draw.line(surface, BLACK, (r.left, r.bottom), (r.left, r.top), 3)
        pygame.draw.polygon(surface, BLACK, [(r.right + 12, r.bottom), (r.right, r.bottom - 6), (r.right, r.bottom + 6)])
        pygame.draw.polygon(surface, BLACK, [(r.left, r.top - 12), (r.left - 6, r.top), (r.left + 6, r.top)])
        draw_text(surface, "q_total added heat (J)", r.centerx, r.bottom + 44, FONT, BLACK, center=True)
        draw_text(surface, "T (C)", r.left - 50, r.top - 36, FONT)

        self.protected_label_rects = []
        phase_labels = [(self.Tm, f"T melting = {self.Tm:g}C"), (self.Tb, f"T boiling = {self.Tb:g}C")]
        occupied_y = []
        for temp, label in phase_labels:
            if self.y_min <= temp <= self.y_max:
                y = self.T_to_y(temp)
                pygame.draw.line(surface, GRAY, (r.left - 8, y), (r.left + 8, y), 2)
                label_img = SMALL.render(label, True, BLACK)
                label_rect = label_img.get_rect(topleft=(8, int(y - 10)))
                if all(abs(label_rect.centery - old_y) > label_rect.height + 4 for old_y in occupied_y):
                    surface.blit(label_img, label_rect)
                    self.protected_label_rects.append(label_rect.inflate(8, 8))
                    occupied_y.append(label_rect.centery)

        if self.axis_numbers_visible:
            # Evenly spaced ticks
            tick_count = 5

            # Y axis (even spacing)
            for i in range(tick_count + 1):
                t = self.y_min + i * (self.y_max - self.y_min) / tick_count
                y = self.T_to_y(t)
                pygame.draw.line(surface, BLACK, (r.left - 6, y), (r.left, y), 2)
                draw_text(surface, f"{t:.0f}", r.left - 60, y - 8, SMALL)

            # X axis (even spacing, values multiples of 10)
            for i in range(tick_count + 1):
                q = i * self.x_max / tick_count
                q_rounded = int(round(q / 10.0) * 10)
                x = self.q_to_x(q)
                pygame.draw.line(surface, BLACK, (x, r.bottom), (x, r.bottom + 6), 2)
                draw_text(surface, f"{q_rounded}", x, r.bottom + 14, SMALL, center=True)

    def trace_color(self, q):
        if self.q_melt_start <= q <= self.q_melt_end:
            f = (q - self.q_melt_start) / max(1e-9, self.q_melt_end - self.q_melt_start)
            return color_lerp(PURPLE, BLUE, f)
        if self.q_melt_end < q < self.q_boil_start:
            return BLUE
        if self.q_boil_start <= q <= self.q_boil_end:
            f = (q - self.q_boil_start) / max(1e-9, self.q_boil_end - self.q_boil_start)
            return color_lerp(BLUE, ORANGE, f)
        if q > self.q_boil_end:
            return ORANGE
        return PURPLE

    def draw_trace(self, surface):
        for i in range(1, len(self.trace)):
            q1, t1 = self.trace[i - 1]
            q2, t2 = self.trace[i]
            mid = (q1 + q2) / 2
            pygame.draw.line(surface, self.trace_color(mid), (self.q_to_x(q1), self.T_to_y(t1)), (self.q_to_x(q2), self.T_to_y(t2)), 5)

    def choose_particle_box_position(self, px, py):
        margin = 12
        bw, bh = self.box.w, self.box.h
        info_rect = pygame.Rect(self.plot_rect.left + 10, self.plot_rect.top + 6, 270, 115)
        point_rect = pygame.Rect(int(px) - 20, int(py) - 20, 40, 40)
        axis_rects = [
            pygame.Rect(self.plot_rect.left - 70, self.plot_rect.top - 45, 95, self.plot_rect.height + 95),
            pygame.Rect(self.plot_rect.left - 20, self.plot_rect.bottom - 5, self.plot_rect.width + 85, 65),
            info_rect,
            point_rect,
        ]
        protected = axis_rects + getattr(self, "protected_label_rects", [])

        raw_candidates = [
            (px + 34, py - bh / 2),
            (px - bw - 34, py - bh / 2),
            (px + 34, py - bh - 24),
            (px - bw - 34, py - bh - 24),
            (px + 34, py + 24),
            (px - bw - 34, py + 24),
            (self.plot_rect.right + 20, self.plot_rect.top + 20),
            (self.plot_rect.right + 20, self.plot_rect.bottom - bh - 20),
        ]

        candidates = []
        for x, y in raw_candidates:
            x = clamp(x, margin, WIDTH - bw - margin)
            y = clamp(y, margin, HEIGHT - bh - 95)
            rect = pygame.Rect(int(x), int(y), bw, bh)
            collisions = sum(rect.inflate(10, 10).colliderect(p) for p in protected)
            distance = math.hypot(rect.centerx - px, rect.centery - py)
            off_plot_penalty = 0 if self.plot_rect.colliderect(rect) else 80
            candidates.append((collisions, distance + off_plot_penalty, rect))

        candidates.sort(key=lambda item: (item[0], item[1]))
        return candidates[0][2]

    def draw_point_and_particles(self, surface, dt):
        px = self.q_to_x(self.q_total)
        py = self.T_to_y(self.T)
        pygame.draw.circle(surface, RED, (int(px), int(py)), 9)
        pygame.draw.circle(surface, BLACK, (int(px), int(py)), 9, 2)

        solid_frac = 0 if self.Tm == self.Tmin else clamp((min(self.T, self.Tm) - self.Tmin) / (self.Tm - self.Tmin), 0, 1)
        melt_frac = 0.0
        if self.q_melt_start <= self.q_total <= self.q_melt_end:
            melt_frac = (self.q_total - self.q_melt_start) / max(1e-9, self.m * self.Hfus)
        elif self.q_total > self.q_melt_end:
            melt_frac = 1.0

        liquid_frac = 0.0
        if self.q_melt_end <= self.q_total <= self.q_boil_start:
            liquid_frac = (self.q_total - self.q_melt_end) / max(1e-9, self.q_boil_start - self.q_melt_end)
        elif self.q_total > self.q_boil_start:
            liquid_frac = 1.0

        boil_frac = 0.0
        if self.q_boil_start <= self.q_total <= self.q_boil_end:
            boil_frac = (self.q_total - self.q_boil_start) / max(1e-9, self.m * self.Hvap)
        elif self.q_total > self.q_boil_end:
            boil_frac = 1.0

        gas_heat_frac = 0.0
        if self.q_total > self.q_boil_end:
            gas_heat_frac = clamp((self.q_total - self.q_boil_end) / max(1e-9, self.q_gas_end - self.q_boil_end), 0, 1)

        self.box.update(dt, self.phase_for_q(), solid_frac, melt_frac, liquid_frac, boil_frac, gas_heat_frac)

        rect = self.choose_particle_box_position(px, py)
        self.box.draw(surface, rect.x, rect.y)

    def draw_ui(self, surface):
        self.add_btn.draw(surface)
        self.remove_btn.draw(surface)
        self.add_input.draw(surface)
        self.remove_input.draw(surface)
        self.full_btn.text = "Window" if FULLSCREEN else "Full"
        self.full_btn.draw(surface)
        self.menu_btn.draw(surface)
        draw_text(surface, "Keyboard: <- remove heat, -> add heat, F fullscreen, +/- resize", 365, HEIGHT - 60, SMALL)
        draw_text(surface, "Credits: T. Aleksandrov", self.add_btn.rect.left, self.add_btn.rect.bottom + 8, SMALL, GRAY)
        # Current information is at the upper left, to the right of the y-axis.
        info_x = self.plot_rect.left + 18
        info_y = self.plot_rect.top + 12
        pygame.draw.rect(surface, (255, 255, 255), (info_x - 8, info_y - 6, 255, 104), border_radius=8)
        pygame.draw.rect(surface, LIGHT_GRAY, (info_x - 8, info_y - 6, 255, 104), 1, border_radius=8)
        draw_text(surface, f"T = {self.T:.2f} C", info_x, info_y, FONT)
        draw_text(surface, f"q_total = {self.q_total:.2f} J", info_x, info_y + 26, FONT)
        phase_name = self.phase_for_q()
        if phase_name == "melting":
            phase_name = "solid + liquid"
        elif phase_name == "boiling":
            phase_name = "liquid + gas"
        draw_text(surface, f"phase: {phase_name}", info_x, info_y + 52, FONT)
        
        if self.warning_timer > 0:
            self.warning_timer -= 1
            msg_img = FONT.render(self.warning, True, RED)
            msg_w = max(520, msg_img.get_width() + 36)
            msg_rect = pygame.Rect((WIDTH - msg_w) // 2, 25, msg_w, 38)
            pygame.draw.rect(surface, (255, 235, 230), msg_rect, border_radius=10)
            pygame.draw.rect(surface, RED, msg_rect, 2, border_radius=10)
            surface.blit(msg_img, msg_img.get_rect(center=msg_rect.center))

    def draw(self, surface, dt):
        surface.fill(BG)
        self.draw_axes(surface)
        self.draw_trace(surface)
        self.draw_point_and_particles(surface, dt)
        self.draw_ui(surface)


class Menu:
    def __init__(self):
        labels = [
            ("Melting point T_melting, C", "0"),
            ("Boiling point T_boiling, C", "100"),
            ("c_solid, J/(gC)", "2.1"),
            ("c_liquid, J/(gC)", "4.18"),
            ("c_gas, J/(gC)", "2.0"),
            ("H_fus, J/g", "334"),
            ("H_vap, J/g", "2260"),
            ("Initial mass m, g", "10"),
        ]
        self.inputs = []
        x0, y0 = 120, 180
        for i, (label, value) in enumerate(labels):
            col = i % 2
            row = i // 2
            rect = (x0 + col * 500, y0 + row * 82, 235, 40)
            self.inputs.append(TextInput(label, value, rect, allow_negative=("point" in label)))
        self.start_btn = Button("Start", (510, 575, 200, 64), GREEN, WHITE)
        self.error = ""

    def params(self):
        keys = ["T_melting", "T_boiling", "c_solid", "c_liquid", "c_gas", "H_fus", "H_vap", "m"]
        return {key: inp.value() for key, inp in zip(keys, self.inputs)}

    def validate(self):
        p = self.params()
        if p["T_boiling"] <= p["T_melting"]:
            return "Boiling point must be greater than melting point."
        for key in ["c_solid", "c_liquid", "c_gas", "H_fus", "H_vap", "m"]:
            if p[key] <= 0:
                return f"{key} must be greater than zero."
        return ""

    def handle_event(self, event):
        for inp in self.inputs:
            inp.handle_event(event)
        if self.start_btn.clicked(event):
            self.error = self.validate()
            if not self.error:
                return Game(self.params())
        return None

    def draw(self, surface):
        surface.fill(BG)
        draw_text(surface, "Heat It", WIDTH // 2, 72, TITLE, BLACK, center=True)
        draw_text(surface, "External pressure is fixed at 1 atm. Enter physical constants, then start.", WIDTH // 2, 122, FONT, GRAY, center=True)
        for inp in self.inputs:
            inp.draw(surface)
        self.start_btn.draw(surface)
        if self.error:
            draw_text(surface, self.error, WIDTH // 2, 655, FONT, RED, center=True)


async def main():
    scene = Menu()
    running = True

    while running:
        dt = CLOCK.tick(FPS) / 1000.0

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                if FULLSCREEN:
                    set_window_size(1220, 780, fullscreen=False)
                    if hasattr(scene, "refresh_layout"):
                        scene.refresh_layout()
                else:
                    running = False
            else:
                if event.type == pygame.VIDEORESIZE and not FULLSCREEN:
                    set_window_size(event.w, event.h, fullscreen=False)
                    if hasattr(scene, "refresh_layout"):
                        scene.refresh_layout()
                result = scene.handle_event(event)
                if result == "menu":
                    scene = Menu()
                elif result is not None:
                    scene = result

        if isinstance(scene, Game):
            scene.draw(SCREEN, dt)
        else:
            scene.draw(SCREEN)

        pygame.display.flip()
        await asyncio.sleep(0)

    pygame.quit()


if __name__ == "__main__":
    asyncio.run(main())
