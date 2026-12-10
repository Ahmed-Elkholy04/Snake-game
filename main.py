import ctypes
import math
import os
import random
import time
import glfw
import glm
import numpy as np
from OpenGL import GL

try:
    import pygame
    HAS_PYGAME = True
except ImportError:
    HAS_PYGAME = False

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False


TEXTURE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "textures")

GRID_COLS = 24
GRID_ROWS = 16
MOVE_INTERVAL = 0.13
SCORE_PER_EVOLUTION = 3

# Fallback Nokia LCD palette if snakeset.png is missing or PIL/pygame is unavailable
LCD_BG = (0.608, 0.737, 0.059)
LCD_DARK = (0.059, 0.220, 0.059)

# Score-based tint variations applied to the snake sprites as score rises
SNAKE_STAGES = [
    (1.00, 1.00, 1.00),  # Stage 0: natural brown & tan
    (0.75, 1.08, 0.75),  # Stage 1: emerald (3+ pts)
    (0.78, 0.90, 1.15),  # Stage 2: cobalt (6+ pts)
    (1.15, 0.76, 0.82),  # Stage 3: crimson (9+ pts)
]

# (x0, y0, x1, y1) in pixels of snakeset.png -- TUNE THESE (run with SNAKE_DEBUG=1)
SPRITE_BOXES = {
    "body":   (82, 50, 106, 74),    # straight vertical piece
    "corner": (82, 8, 110, 36),     # top-left bend: connects DOWN and RIGHT
    "head":   (78, 136, 110, 184),  # head, pointing DOWN
    "tail":   (0, 138, 30, 162),    # tail tip
}
TAIL_NATIVE_DIR = (1, 0)  # direction the tail tip points in the sheet


class SoundBank:
    """Synthesizes simple retro sound effects in memory using numpy + pygame.mixer."""

    def __init__(self):
        self.enabled = False
        self.sounds = {}
        if not HAS_PYGAME:
            return
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=22050, size=-16, channels=1, buffer=512)
            self.enabled = True
            self.sounds["turn"] = self._make_tone(320.0, 0.035, wave="square", volume=0.10)
            self.sounds["eat"] = self._make_tone(660.0, 0.09, wave="sine", volume=0.20)
            self.sounds["evolve"] = self._make_tone(880.0, 0.16, wave="square", volume=0.18)
            self.sounds["gameover"] = self._make_tone(150.0, 0.35, wave="sawtooth", volume=0.24)
        except Exception:
            self.enabled = False

    def _make_tone(self, freq, duration, wave="sine", volume=0.2):
        sample_rate = 22050
        n_samples = max(1, int(sample_rate * duration))
        t = np.linspace(0.0, duration, n_samples, endpoint=False)
        if wave == "square":
            signal = np.sign(np.sin(2.0 * np.pi * freq * t))
        elif wave == "sawtooth":
            signal = 2.0 * (t * freq - np.floor(0.5 + t * freq))
        else:
            signal = np.sin(2.0 * np.pi * freq * t)

        envelope = np.linspace(1.0, 0.0, n_samples)
        pcm = (signal * envelope * volume * 32767.0).astype(np.int16)
        return pygame.mixer.Sound(buffer=pcm.tobytes())

    def play(self, name):
        if self.enabled and name in self.sounds:
            self.sounds[name].play()

    def close(self):
        if self.enabled:
            try:
                pygame.mixer.quit()
            except Exception:
                pass


QUAD_VERTEX_SHADER = """
#version 330 core
layout (location = 0) in vec2 aPos;
layout (location = 1) in vec2 aTexCoord;
uniform mat4 uTransform;
uniform vec2 uUvScale;
uniform vec2 uUvOffset;
out vec2 vTexCoord;

void main() {
    vTexCoord = aTexCoord * uUvScale + uUvOffset;
    gl_Position = uTransform * vec4(aPos, 0.0, 1.0);
}
"""

QUAD_FRAGMENT_SHADER = """
#version 330 core
in vec2 vTexCoord;
out vec4 FragColor;
uniform vec3 uColor;
uniform sampler2D uTex;
uniform float uUseTex;

void main() {
    vec4 base = vec4(uColor, 1.0);
    if (uUseTex > 0.5) {
        vec4 tex_sample = texture(uTex, vTexCoord);
        base = vec4(tex_sample.rgb * uColor, tex_sample.a);
    }
    if (base.a < 0.08) {
        discard;
    }
    FragColor = base;
}
"""

TEXT_VERTEX_SHADER = """
#version 330 core
layout (location = 0) in vec2 aPos;
layout (location = 1) in vec2 aTexCoord;
uniform mat4 uTransform;
out vec2 vTexCoord;

void main() {
    vTexCoord = aTexCoord;
    gl_Position = uTransform * vec4(aPos, 0.0, 1.0);
}
"""

TEXT_FRAGMENT_SHADER = """
#version 330 core
in vec2 vTexCoord;
out vec4 FragColor;
uniform sampler2D uFontTex;
uniform vec3 uTextColor;

void main() {
    float alpha = texture(uFontTex, vTexCoord).r;
    if (alpha < 0.25) {
        discard;
    }
    FragColor = vec4(uTextColor, 1.0);
}
"""


FONT_5X7 = {
    " ": ["00000", "00000", "00000", "00000", "00000", "00000", "00000"],
    ":": ["00000", "00100", "00100", "00000", "00100", "00100", "00000"],
    "0": ["01110", "10001", "10011", "10101", "11001", "10001", "01110"],
    "1": ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
    "2": ["01110", "10001", "00001", "00110", "01000", "10000", "11111"],
    "3": ["11110", "00001", "00001", "01110", "00001", "00001", "11110"],
    "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
    "5": ["11111", "10000", "11110", "00001", "00001", "10001", "01110"],
    "6": ["01110", "10000", "10000", "11110", "10001", "10001", "01110"],
    "7": ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
    "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
    "9": ["01110", "10001", "10001", "01111", "00001", "00001", "01110"],
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "B": ["11110", "10001", "10001", "11110", "10001", "10001", "11110"],
    "C": ["01110", "10001", "10000", "10000", "10000", "10001", "01110"],
    "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
    "G": ["01110", "10001", "10000", "10111", "10001", "10001", "01111"],
    "I": ["01110", "00100", "00100", "00100", "00100", "00100", "01110"],
    "M": ["10001", "11011", "10101", "10101", "10001", "10001", "10001"],
    "O": ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
    "P": ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
    "R": ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
    "S": ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
    "T": ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
    "U": ["10001", "10001", "10001", "10001", "10001", "10001", "01110"],
    "V": ["10001", "10001", "10001", "10001", "10001", "01010", "00100"],
    "W": ["10001", "10001", "10001", "10101", "10101", "11011", "10001"],
    "Y": ["10001", "10001", "01010", "00100", "00100", "00100", "00100"],
}


def compile_shader(source, shader_type):
    shader = GL.glCreateShader(shader_type)
    GL.glShaderSource(shader, source)
    GL.glCompileShader(shader)
    if not GL.glGetShaderiv(shader, GL.GL_COMPILE_STATUS):
        log = GL.glGetShaderInfoLog(shader).decode("utf-8", errors="replace")
        raise RuntimeError(f"Shader compile error:\n{log}")
    return shader


def create_program(vs_src, fs_src):
    vs = compile_shader(vs_src, GL.GL_VERTEX_SHADER)
    fs = compile_shader(fs_src, GL.GL_FRAGMENT_SHADER)
    program = GL.glCreateProgram()
    GL.glAttachShader(program, vs)
    GL.glAttachShader(program, fs)
    GL.glLinkProgram(program)
    if not GL.glGetProgramiv(program, GL.GL_LINK_STATUS):
        log = GL.glGetProgramInfoLog(program).decode("utf-8", errors="replace")
        raise RuntimeError(f"Program link error:\n{log}")
    GL.glDeleteShader(vs)
    GL.glDeleteShader(fs)
    return program


def _resolve_snakeset_path():
    for fname in ("snakeset.png", "snakeset.jpg", "snakeset.jpeg", "snakeset.webp", "snakeset"):
        p = os.path.join(TEXTURE_DIR, fname)
        if os.path.isfile(p):
            return p
    return None


def _key_out_white(rgba):
    """Makes near-white background pixels transparent while preserving snake & berry pixels."""
    out = rgba.copy()
    rgb = out[:, :, :3].astype(np.float32)
    min_ch = np.min(rgb, axis=2)
    mean_ch = np.mean(rgb, axis=2)
    white_mask = (min_ch > 225.0) & (mean_ch > 235.0)
    out[white_mask, 3] = 0
    return out


def _crop_to_opaque_bounds(rgba, pad=2):
    """Trims transparent margin around a sprite so the texture fills its quad cleanly."""
    ys, xs = np.where(rgba[:, :, 3] > 20)
    if len(xs) == 0 or len(ys) == 0:
        return rgba
    h, w, _ = rgba.shape
    x0 = max(0, int(xs.min()) - pad)
    x1 = min(w, int(xs.max()) + pad + 1)
    y0 = max(0, int(ys.min()) - pad)
    y1 = min(h, int(ys.max()) + pad + 1)
    return rgba[y0:y1, x0:x1]


def _upload_rgba_texture(rgba, repeat=False):
    h, w, _ = rgba.shape
    flipped = np.ascontiguousarray(rgba[::-1, :, :])
    GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
    tex_id = GL.glGenTextures(1)
    GL.glBindTexture(GL.GL_TEXTURE_2D, tex_id)
    GL.glTexImage2D(
        GL.GL_TEXTURE_2D, 0, GL.GL_RGBA, w, h, 0,
        GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, flipped
    )
    wrap_mode = GL.GL_REPEAT if repeat else GL.GL_CLAMP_TO_EDGE
    filter_mode = GL.GL_LINEAR if not repeat else GL.GL_NEAREST
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, filter_mode)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, filter_mode)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, wrap_mode)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, wrap_mode)
    GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
    return tex_id


def _crop_px(arr, box, trim=False):
    x0, y0, x1, y1 = box
    c = _key_out_white(arr[y0:y1, x0:x1])
    return _crop_to_opaque_bounds(c, pad=0) if trim else c


def load_snakeset_textures():
    """Extracts grass, berry and the snake sprites (body/corner/head/tail) from snakeset.png."""
    textures = {"bg": None, "berry": None, "body": None, "corner": None, "head": None, "tail": None}
    path = _resolve_snakeset_path()
    if path is None or not HAS_PIL:
        return textures
    try:
        img = Image.open(path).convert("RGBA")
        w, h = img.size
        arr = np.array(img, dtype=np.uint8)

        # Grass tile
        gx0, gy0, gx1, gy1 = int(w * 0.01), int(h * 0.42), int(w * 0.23), int(h * 0.64)
        grass = arr[gy0:gy1, gx0:gx1]
        if grass.size > 0:
            textures["bg"] = _upload_rgba_texture(grass, repeat=True)

        # Berry
        bx0, by0, bx1, by1 = int(w * 0.80), int(h * 0.70), int(w * 0.96), int(h * 0.93)
        berry = _crop_to_opaque_bounds(_key_out_white(arr[by0:by1, bx0:bx1]), pad=1)
        if berry.size > 0:
            textures["berry"] = _upload_rgba_texture(berry)

        # Snake sprites
        for name, box in SPRITE_BOXES.items():
            crop = _crop_px(arr, box, trim=name in ("head", "tail"))
            if crop.size:
                textures[name] = _upload_rgba_texture(crop)
                if os.environ.get("SNAKE_DEBUG"):
                    Image.fromarray(crop).save(f"debug_{name}.png")
    except Exception as e:
        print("texture load failed:", e)
    return textures


class TextRenderer:
    """Renders crisp pixel-style text using a 5x7 bitmap texture."""

    def __init__(self):
        self.glyph_w = 5
        self.glyph_h = 7
        self.chars = sorted(FONT_5X7.keys())
        self.char_to_index = {ch: idx for idx, ch in enumerate(self.chars)}

        tex_w = len(self.chars) * self.glyph_w
        tex_h = self.glyph_h
        bitmap = np.zeros((tex_h, tex_w), dtype=np.uint8)

        for idx, ch in enumerate(self.chars):
            rows = FONT_5X7[ch]
            x_base = idx * self.glyph_w
            for r in range(self.glyph_h):
                for c in range(self.glyph_w):
                    if rows[r][c] == "1":
                        bitmap[r, x_base + c] = 255

        self.program = create_program(TEXT_VERTEX_SHADER, TEXT_FRAGMENT_SHADER)
        self.loc_transform = GL.glGetUniformLocation(self.program, "uTransform")
        self.loc_color = GL.glGetUniformLocation(self.program, "uTextColor")
        self.loc_tex = GL.glGetUniformLocation(self.program, "uFontTex")

        self.vao = GL.glGenVertexArrays(1)
        self.vbo = GL.glGenBuffers(1)
        self.ebo = GL.glGenBuffers(1)
        self.tex = GL.glGenTextures(1)

        quad_data = np.array([
            -0.5, -0.5, 0.0, 1.0,
             0.5, -0.5, 1.0, 1.0,
             0.5,  0.5, 1.0, 0.0,
            -0.5,  0.5, 0.0, 0.0,
        ], dtype=np.float32)
        indices = np.array([0, 1, 2, 2, 3, 0], dtype=np.uint32)

        GL.glBindVertexArray(self.vao)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.vbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, quad_data.nbytes, quad_data, GL.GL_DYNAMIC_DRAW)

        GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, self.ebo)
        GL.glBufferData(GL.GL_ELEMENT_ARRAY_BUFFER, indices.nbytes, indices, GL.GL_STATIC_DRAW)

        stride = 4 * 4
        GL.glVertexAttribPointer(0, 2, GL.GL_FLOAT, GL.GL_FALSE, stride, ctypes.c_void_p(0))
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribPointer(1, 2, GL.GL_FLOAT, GL.GL_FALSE, stride, ctypes.c_void_p(2 * 4))
        GL.glEnableVertexAttribArray(1)

        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.tex)
        GL.glTexImage2D(
            GL.GL_TEXTURE_2D, 0, GL.GL_RED, tex_w, tex_h, 0,
            GL.GL_RED, GL.GL_UNSIGNED_BYTE, bitmap
        )
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_NEAREST)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_NEAREST)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)

    def draw_text(self, text, x, y, char_w=0.036, char_h=0.056, spacing=0.008, color=LCD_DARK, centered=True):
        upper = text.upper()
        n = len(upper)
        if n == 0:
            return

        total_w = n * char_w + (n - 1) * spacing
        start_x = (x - total_w * 0.5 + char_w * 0.5) if centered else (x + char_w * 0.5)

        GL.glUseProgram(self.program)
        GL.glBindVertexArray(self.vao)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.tex)
        GL.glUniform1i(self.loc_tex, 0)
        GL.glUniform3f(self.loc_color, color[0], color[1], color[2])

        num_glyphs = len(self.chars)
        for i, ch in enumerate(upper):
            glyph_idx = self.char_to_index.get(ch, self.char_to_index[" "])
            u0 = glyph_idx / num_glyphs
            u1 = (glyph_idx + 1) / num_glyphs

            glyph_verts = np.array([
                -0.5, -0.5, u0, 1.0,
                 0.5, -0.5, u1, 1.0,
                 0.5,  0.5, u1, 0.0,
                -0.5,  0.5, u0, 0.0,
            ], dtype=np.float32)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.vbo)
            GL.glBufferSubData(GL.GL_ARRAY_BUFFER, 0, glyph_verts.nbytes, glyph_verts)

            gx = start_x + i * (char_w + spacing)
            transform = glm.mat4(1.0)
            transform = glm.translate(transform, glm.vec3(gx, y, 0.0))
            transform = glm.scale(transform, glm.vec3(char_w, char_h, 1.0))
            GL.glUniformMatrix4fv(self.loc_transform, 1, GL.GL_FALSE, glm.value_ptr(transform))
            GL.glDrawElements(GL.GL_TRIANGLES, 6, GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))

    def close(self):
        GL.glDeleteTextures([self.tex])
        GL.glDeleteVertexArrays(1, [self.vao])
        GL.glDeleteBuffers(2, [self.vbo, self.ebo])
        GL.glDeleteProgram(self.program)


class SnakeGame:
    """Grid state and movement rules for Snake."""

    def __init__(self, cols, rows, sound):
        self.cols = cols
        self.rows = rows
        self.sound = sound
        self.reset()

    def reset(self):
        mid_x = self.cols // 2
        mid_y = self.rows // 2
        self.snake = [(mid_x, mid_y), (mid_x - 1, mid_y), (mid_x - 2, mid_y)]
        self.direction = (1, 0)
        self.dir_queue = []
        self.score = 0
        self.game_over = False
        self.won = False
        self.berry = self._spawn_berry()

    def stage_index(self):
        return (self.score // SCORE_PER_EVOLUTION) % len(SNAKE_STAGES)

    def queue_direction(self, new_dir):
        if self.game_over:
            return
        last_dir = self.dir_queue[-1] if self.dir_queue else self.direction
        if new_dir != last_dir and (new_dir[0] + last_dir[0] != 0 or new_dir[1] + last_dir[1] != 0):
            if len(self.dir_queue) < 2:
                self.dir_queue.append(new_dir)
                self.sound.play("turn")

    def _spawn_berry(self):
        occupied = set(self.snake)
        free_cells = [
            (x, y)
            for x in range(self.cols)
            for y in range(self.rows)
            if (x, y) not in occupied
        ]
        if not free_cells:
            return None
        return random.choice(free_cells)

    def step(self):
        if self.game_over:
            return

        if self.dir_queue:
            self.direction = self.dir_queue.pop(0)

        head_x, head_y = self.snake[0]
        next_pos = (head_x + self.direction[0], head_y + self.direction[1])

        if not (0 <= next_pos[0] < self.cols and 0 <= next_pos[1] < self.rows):
            self.game_over = True
            self.sound.play("gameover")
            return

        will_eat = next_pos == self.berry
        body_to_check = self.snake if will_eat else self.snake[:-1]

        if next_pos in body_to_check:
            self.game_over = True
            self.sound.play("gameover")
            return

        self.snake.insert(0, next_pos)

        if will_eat:
            prev_stage = self.stage_index()
            self.score += 1
            new_stage = self.stage_index()
            if new_stage != prev_stage:
                self.sound.play("evolve")
            else:
                self.sound.play("eat")

            self.berry = self._spawn_berry()
            if self.berry is None:
                self.won = True
                self.game_over = True
        else:
            self.snake.pop()


def draw_quad(
    vao,
    ebo,
    loc_transform,
    loc_color,
    loc_tex,
    loc_use_tex,
    loc_uv_scale,
    loc_uv_offset,
    x,
    y,
    sx,
    sy,
    color,
    angle=0.0,
    tex_id=None,
    uv_scale=(1.0, 1.0),
    uv_offset=(0.0, 0.0),
):
    GL.glBindVertexArray(vao)
    GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, ebo)

    transform = glm.mat4(1.0)
    transform = glm.translate(transform, glm.vec3(x, y, 0.0))
    transform = glm.rotate(transform, angle, glm.vec3(0.0, 0.0, 1.0))
    transform = glm.scale(transform, glm.vec3(sx, sy, 1.0))

    GL.glUniformMatrix4fv(loc_transform, 1, GL.GL_FALSE, glm.value_ptr(transform))
    GL.glUniform3f(loc_color, color[0], color[1], color[2])
    GL.glUniform2f(loc_uv_scale, uv_scale[0], uv_scale[1])
    GL.glUniform2f(loc_uv_offset, uv_offset[0], uv_offset[1])

    if tex_id is not None:
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, tex_id)
        GL.glUniform1i(loc_tex, 0)
        GL.glUniform1f(loc_use_tex, 1.0)
    else:
        GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
        GL.glUniform1f(loc_use_tex, 0.0)

    GL.glDrawElements(GL.GL_TRIANGLES, 6, GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))


def direction_to_angle(dx, dy):
    if dx == 1 and dy == 0:
        return 0.0
    if dx == -1 and dy == 0:
        return math.pi
    if dx == 0 and dy == 1:
        return math.pi * 0.5
    return -math.pi * 0.5


def draw_textured_snake(vao, ebo, locs, textures, game, cell_center_fn, cell_w, cell_h):
    """
    Draws the snake using separate sprites: head, body, corner, tail.

    Sprite orientation conventions (as cropped from snakeset.png):
      - head:   points DOWN
      - body:   vertical piece
      - corner: connects DOWN and RIGHT
      - tail:   tip points along TAIL_NATIVE_DIR
    """
    (loc_transform, loc_color, loc_tex, loc_use_tex, loc_uv_scale, loc_uv_offset) = locs

    stage_tint = SNAKE_STAGES[game.stage_index()]
    have_sprites = all(textures.get(k) is not None for k in ("body", "corner", "head"))
    n = len(game.snake)

    def dq(x, y, sx, sy, angle, tex):
        draw_quad(
            vao, ebo, loc_transform, loc_color, loc_tex, loc_use_tex,
            loc_uv_scale, loc_uv_offset,
            x, y, sx, sy,
            stage_tint if tex is not None else LCD_DARK,
            angle=angle, tex_id=tex,
        )

    def sprite_angle_from_down(d):
        return direction_to_angle(d[0], d[1]) + math.pi * 0.5

    def sub(a, b):
        return (a[0] - b[0], a[1] - b[1])

    # Corner sprite natively connects DOWN and RIGHT; values = CCW 90-degree turns
    corner_rot = {
        frozenset([(0, -1), (1, 0)]): 0,   # down + right (native)
        frozenset([(1, 0), (0, 1)]): 1,    # right + up
        frozenset([(0, 1), (-1, 0)]): 2,   # up + left
        frozenset([(-1, 0), (0, -1)]): 3,  # left + down
    }

    # Tail -> head so the head ends up on top
    for idx in range(n - 1, -1, -1):
        cur = game.snake[idx]
        cx, cy = cell_center_fn(cur[0], cur[1])

        if not have_sprites:
            dq(cx, cy, cell_w * 0.9, cell_h * 0.9, 0.0, None)
            continue

        # Head
        if idx == 0:
            dq(cx, cy, cell_w * 1.3, cell_h * 1.3,
               sprite_angle_from_down(game.direction), textures["head"])
            continue

        # Tail
        if idx == n - 1:
            d_in = sub(game.snake[idx - 1], cur)
            if textures.get("tail") is not None:
                tail_away = (-d_in[0], -d_in[1])
                native = direction_to_angle(TAIL_NATIVE_DIR[0], TAIL_NATIVE_DIR[1])
                dq(cx, cy, cell_w, cell_h,
                   direction_to_angle(tail_away[0], tail_away[1]) - native,
                   textures["tail"])
            else:
                dq(cx, cy, cell_w, cell_h, sprite_angle_from_down(d_in), textures["body"])
            continue

        # Middle: straight or corner
        d_in = sub(game.snake[idx - 1], cur)
        d_out = sub(game.snake[idx + 1], cur)
        if d_in[0] == -d_out[0] and d_in[1] == -d_out[1]:
            dq(cx, cy, cell_w, cell_h, sprite_angle_from_down(d_in), textures["body"])
        else:
            k = corner_rot.get(frozenset([d_in, d_out]), 0)
            dq(cx, cy, cell_w, cell_h, k * math.pi * 0.5, textures["corner"])


def main():
    if not glfw.init():
        raise RuntimeError("Failed to initialize GLFW")

    glfw.window_hint(glfw.CONTEXT_VERSION_MAJOR, 3)
    glfw.window_hint(glfw.CONTEXT_VERSION_MINOR, 3)
    glfw.window_hint(glfw.OPENGL_PROFILE, glfw.OPENGL_CORE_PROFILE)
    glfw.window_hint(glfw.OPENGL_FORWARD_COMPAT, GL.GL_TRUE)  # needed on macOS, harmless elsewhere

    window = glfw.create_window(840, 640, "Textured Snake", None, None)
    if not window:
        glfw.terminate()
        raise RuntimeError("Failed to create GLFW window")

    glfw.make_context_current(window)
    GL.glEnable(GL.GL_BLEND)
    GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)

    sound = SoundBank()

    vertices = np.array([
        # x,    y,     u,    v
        -0.5, -0.5,  0.0,  0.0,
         0.5, -0.5,  1.0,  0.0,
         0.5,  0.5,  1.0,  1.0,
        -0.5,  0.5,  0.0,  1.0,
    ], dtype=np.float32)
    indices = np.array([0, 1, 2, 2, 3, 0], dtype=np.uint32)

    vao = GL.glGenVertexArrays(1)
    vbo = GL.glGenBuffers(1)
    ebo = GL.glGenBuffers(1)

    GL.glBindVertexArray(vao)
    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, vbo)
    GL.glBufferData(GL.GL_ARRAY_BUFFER, vertices.nbytes, vertices, GL.GL_STATIC_DRAW)
    GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, ebo)
    GL.glBufferData(GL.GL_ELEMENT_ARRAY_BUFFER, indices.nbytes, indices, GL.GL_STATIC_DRAW)

    stride = 4 * 4
    GL.glVertexAttribPointer(0, 2, GL.GL_FLOAT, GL.GL_FALSE, stride, ctypes.c_void_p(0))
    GL.glEnableVertexAttribArray(0)
    GL.glVertexAttribPointer(1, 2, GL.GL_FLOAT, GL.GL_FALSE, stride, ctypes.c_void_p(2 * 4))
    GL.glEnableVertexAttribArray(1)

    quad_program = create_program(QUAD_VERTEX_SHADER, QUAD_FRAGMENT_SHADER)
    loc_transform = GL.glGetUniformLocation(quad_program, "uTransform")
    loc_color = GL.glGetUniformLocation(quad_program, "uColor")
    loc_tex = GL.glGetUniformLocation(quad_program, "uTex")
    loc_use_tex = GL.glGetUniformLocation(quad_program, "uUseTex")
    loc_uv_scale = GL.glGetUniformLocation(quad_program, "uUvScale")
    loc_uv_offset = GL.glGetUniformLocation(quad_program, "uUvOffset")

    locs = (loc_transform, loc_color, loc_tex, loc_use_tex, loc_uv_scale, loc_uv_offset)

    textures = load_snakeset_textures()
    text_renderer = TextRenderer()
    game = SnakeGame(GRID_COLS, GRID_ROWS, sound)

    def on_key(win, key, scancode, action, mods):
        if action != glfw.PRESS:
            return
        if key == glfw.KEY_ESCAPE:
            glfw.set_window_should_close(win, True)
            return

        if game.game_over and key in (glfw.KEY_SPACE, glfw.KEY_ENTER):
            game.reset()
            return

        if key in (glfw.KEY_UP, glfw.KEY_W):
            game.queue_direction((0, 1))
        elif key in (glfw.KEY_DOWN, glfw.KEY_S):
            game.queue_direction((0, -1))
        elif key in (glfw.KEY_LEFT, glfw.KEY_A):
            game.queue_direction((-1, 0))
        elif key in (glfw.KEY_RIGHT, glfw.KEY_D):
            game.queue_direction((1, 0))

    glfw.set_key_callback(window, on_key)

    board_left, board_right = -0.88, 0.88
    board_bottom, board_top = -0.88, 0.72
    board_w = board_right - board_left
    board_h = board_top - board_bottom
    cell_w = board_w / GRID_COLS
    cell_h = board_h / GRID_ROWS

    def cell_center(gx, gy):
        return board_left + (gx + 0.5) * cell_w, board_bottom + (gy + 0.5) * cell_h

    start_time = time.perf_counter()
    last_time = start_time
    step_accum = 0.0

    while not glfw.window_should_close(window):
        now = time.perf_counter()
        dt = min(0.05, now - last_time)
        elapsed = now - start_time
        last_time = now

        glfw.poll_events()

        if not game.game_over:
            step_accum += dt
            while step_accum >= MOVE_INTERVAL:
                step_accum -= MOVE_INTERVAL
                game.step()
                if game.game_over:
                    break

        width, height = glfw.get_framebuffer_size(window)
        GL.glViewport(0, 0, width, height)
        GL.glClearColor(0.08, 0.14, 0.07, 1.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT)

        GL.glUseProgram(quad_program)
        GL.glBindVertexArray(vao)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, vbo)
        GL.glVertexAttribPointer(0, 2, GL.GL_FLOAT, GL.GL_FALSE, stride, ctypes.c_void_p(0))
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribPointer(1, 2, GL.GL_FLOAT, GL.GL_FALSE, stride, ctypes.c_void_p(2 * 4))
        GL.glEnableVertexAttribArray(1)

        # Board border
        border_pad = 0.025
        board_center_y = (board_bottom + board_top) * 0.5
        draw_quad(
            vao, ebo, loc_transform, loc_color, loc_tex, loc_use_tex, loc_uv_scale, loc_uv_offset,
            0.0, board_center_y, board_w + border_pad * 2.0, board_h + border_pad * 2.0,
            (0.10, 0.20, 0.08), tex_id=None
        )

        # Background (tiled grass, fallback to LCD_BG)
        if textures["bg"] is not None:
            draw_quad(
                vao, ebo, loc_transform, loc_color, loc_tex, loc_use_tex, loc_uv_scale, loc_uv_offset,
                0.0, board_center_y, board_w, board_h,
                (0.95, 0.98, 0.92), tex_id=textures["bg"], uv_scale=(6.0, 4.0)
            )
        else:
            draw_quad(
                vao, ebo, loc_transform, loc_color, loc_tex, loc_use_tex, loc_uv_scale, loc_uv_offset,
                0.0, board_center_y, board_w, board_h, LCD_BG, tex_id=None
            )

        # Berry
        if game.berry is not None:
            bx, by = cell_center(game.berry[0], game.berry[1])
            pulse = 1.0 + 0.18 * math.sin(elapsed * 7.5)
            bob_y = by + 0.008 * math.sin(elapsed * 6.0)
            sway_angle = 0.18 * math.sin(elapsed * 5.0)
            berry_color = (1.0, 1.0, 1.0) if textures["berry"] is not None else LCD_DARK
            draw_quad(
                vao, ebo, loc_transform, loc_color, loc_tex, loc_use_tex, loc_uv_scale, loc_uv_offset,
                bx, bob_y, cell_w * 1.15 * pulse, cell_h * 1.15 * pulse,
                berry_color, angle=sway_angle, tex_id=textures["berry"]
            )

        # Snake
        draw_textured_snake(vao, ebo, locs, textures, game, cell_center, cell_w, cell_h)

        # Top HUD separator & Game Over overlay
        draw_quad(
            vao, ebo, loc_transform, loc_color, loc_tex, loc_use_tex, loc_uv_scale, loc_uv_offset,
            0.0, 0.78, 1.81, 0.012, (0.65, 0.85, 0.45), tex_id=None
        )
        if game.game_over:
            draw_quad(
                vao, ebo, loc_transform, loc_color, loc_tex, loc_use_tex, loc_uv_scale, loc_uv_offset,
                0.0, -0.08, 1.15, 0.34, (0.09, 0.16, 0.08), tex_id=None
            )

        text_renderer.draw_text(
            f"SCORE:{game.score:03d}",
            x=-0.88, y=0.88, char_w=0.036, char_h=0.056, spacing=0.008,
            color=(0.82, 0.95, 0.55), centered=False
        )

        if game.game_over:
            banner = "YOU WIN" if game.won else "GAME OVER"
            text_renderer.draw_text(
                banner, x=0.0, y=-0.04, char_w=0.052, char_h=0.080, spacing=0.012, color=(0.95, 1.0, 0.75)
            )
            text_renderer.draw_text(
                "PRESS SPACE", x=0.0, y=-0.15, char_w=0.028, char_h=0.044, spacing=0.006, color=(0.75, 0.90, 0.55)
            )

        glfw.swap_buffers(window)

    for tex in textures.values():
        if tex is not None:
            GL.glDeleteTextures([tex])
    text_renderer.close()
    sound.close()
    GL.glDeleteVertexArrays(1, [vao])
    GL.glDeleteBuffers(2, [vbo, ebo])
    GL.glDeleteProgram(quad_program)
    glfw.terminate()


if __name__ == "__main__":
    main()