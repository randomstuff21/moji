"""A stand-in for a demanding game, for the "heavy graphics load" goals. It draws 1440p pictures without a window, holds
6 GB of graphics memory, and does the same amount of work each time, so that results can be compared. On an RTX 4070
SUPER one picture takes about 11.5 ms, which keeps the card about 70% busy at 60 frames per second. Prints the frames per
second. Never change the numbers: earlier scores would no longer mean the same."""
import os
import stat
import sys
import threading
import time

os.environ["QT_QPA_PLATFORM"] = "windows"  # the graphics card isn't used without this

from PyQt6.QtGui import QGuiApplication, QOffscreenSurface, QOpenGLContext, QSurfaceFormat
from PyQt6.QtOpenGL import (QOpenGLFramebufferObject, QOpenGLShader, QOpenGLShaderProgram, QOpenGLVersionFunctionsFactory,
                            QOpenGLVersionProfile, QOpenGLVertexArrayObject)

GIGABYTES, WORK, FPS = 6, 2470, 60
LONGEST = 15 * 60  # seconds. No measurement takes that long, so then it was forgotten: it once held 4.5 GB for two hours
VERTEX = """#version 410
void main() { vec2 p = vec2(gl_VertexID % 2 * 4 - 1, gl_VertexID / 2 * 4 - 1); gl_Position = vec4(p, 0, 1); }"""
FRAGMENT = """#version 410
uniform int n; uniform float t; out vec4 o;
void main() { vec3 v = vec3(gl_FragCoord.xy * .001, t);
              for (int i = 0; i < n; i++) v = sin(v.yzx * 1.7 + v * .3 + float(i)); o = vec4(v, 1); }"""


def end_when_done():
    """Ends when whoever started it is gone or closes its input, and after LONGEST in any case."""
    def wait_for_the_end():
        while sys.stdin.buffer.read(1024):
            pass
        os._exit(0)
    late = threading.Timer(LONGEST, os._exit, (0,))
    late.daemon = True
    late.start()
    if sys.stdin and stat.S_ISFIFO(os.fstat(sys.stdin.fileno()).st_mode):  # tests.goals gives it no input at all, which says nothing
        threading.Thread(target=wait_for_the_end, daemon=True).start()


def main():
    end_when_done()
    app = QGuiApplication([])
    wanted = QSurfaceFormat()
    wanted.setVersion(4, 1)
    wanted.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
    context, surface = QOpenGLContext(), QOffscreenSurface()
    context.setFormat(wanted)
    if not context.create():
        sys.exit("This PC can't run the pretend game (OpenGL 4.1).")
    surface.setFormat(context.format())
    surface.create()
    context.makeCurrent(surface)
    version = QOpenGLVersionProfile()
    version.setVersion(4, 1)
    version.setProfile(wanted.profile())
    gl = QOpenGLVersionFunctionsFactory.get(version, context)
    program, points = QOpenGLShaderProgram(), QOpenGLVertexArrayObject()
    program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, VERTEX)
    program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, FRAGMENT)
    program.link()
    points.create()
    points.bind()
    program.bind()
    gl.glClearColor(.1, .2, .3, 1)
    textures = []
    for _ in range(GIGABYTES * 16):  # 64 MB each
        textures.append(QOpenGLFramebufferObject(4096, 4096))
        textures[-1].bind()
        gl.glClear(0x4000)
    picture = QOpenGLFramebufferObject(2560, 1440)
    picture.bind()
    gl.glViewport(0, 0, 2560, 1440)
    gl.glFinish()
    print("ready", flush=True)
    frames, drawn, since = 0, 0, time.perf_counter()
    due = since
    while True:
        textures[frames % len(textures)].bind()  # as a game does with its textures
        gl.glClear(0x4000)
        picture.bind()
        program.setUniformValue("n", WORK)
        program.setUniformValue("t", frames * .01)
        gl.glDrawArrays(4, 0, 3)
        gl.glFinish()
        frames, drawn = frames + 1, drawn + 1
        due = max(due + 1 / FPS, time.perf_counter() - .05)
        time.sleep(max(0.0, due - time.perf_counter()))
        now = time.perf_counter()
        if now - since >= 1:
            print(f"{drawn / (now - since):.1f}", flush=True)
            drawn, since = 0, now


if __name__ == "__main__":
    main()
