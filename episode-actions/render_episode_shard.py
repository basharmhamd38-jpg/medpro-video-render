import sys, time, subprocess, os
import cv2, numpy as np, onnxruntime as ort

shard = int(sys.argv[1]); total_shards = 20
EPISODE_DUR = 1850.074
seg = EPISODE_DUR / total_shards
start = shard * seg
dur = seg if shard < total_shards - 1 else EPISODE_DUR - start
out = f'episode-shard-{shard:02d}.mp4'

so = ort.SessionOptions(); so.intra_op_num_threads = 4
so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
sess = ort.InferenceSession('episode-actions/hayao.onnx', so, providers=['CPUExecutionProvider'])
name = sess.get_inputs()[0].name
cv2.setNumThreads(2)

def cartoon(img, small):
    x = cv2.cvtColor(small, cv2.COLOR_BGR2RGB).astype(np.float32) / 127.5 - 1
    y = sess.run(None, {name: x[None]})[0][0]
    a = cv2.resize(cv2.cvtColor(((y + 1) * 127.5).clip(0, 255).astype(np.uint8),
                                cv2.COLOR_RGB2BGR), (1280, 720), interpolation=cv2.INTER_CUBIC)
    sty = cv2.resize(cv2.stylization(small, sigma_s=60, sigma_r=0.45),
                     (1280, 720), interpolation=cv2.INTER_CUBIC)
    blend = cv2.addWeighted(a, 0.65, sty, 0.35, 0)
    gray = cv2.medianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), 5)
    edges = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                                  cv2.THRESH_BINARY, 9, 9)
    return cv2.bitwise_and(blend, blend, mask=edges)

fps = 10; total = int(round(dur * fps))
dec = subprocess.Popen(['ffmpeg', '-v', 'error', '-ss', str(start), '-t', str(dur),
                        '-i', 'original.mp4', '-vf', 'fps=10', '-f', 'rawvideo',
                        '-pix_fmt', 'bgr24', '-s', '1280x720', '-'], stdout=subprocess.PIPE)
enc = subprocess.Popen(['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo',
                        '-pix_fmt', 'bgr24', '-s', '1280x720', '-r', '10', '-i', '-',
                        '-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20',
                        '-pix_fmt', 'yuv420p', out], stdin=subprocess.PIPE)
fb = 1280 * 720 * 3
prev_sg = None; prev_out = None; reused = 0; n = 0; t0 = time.time()
while n < total:
    buf = dec.stdout.read(fb)
    if len(buf) < fb:
        break
    img = np.frombuffer(buf, np.uint8).reshape(720, 1280, 3)
    small = cv2.resize(img, (640, 360))
    sg = cv2.resize(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (160, 90))
    if prev_sg is not None and prev_out is not None and \
            float(np.abs(sg.astype(np.int16) - prev_sg.astype(np.int16)).mean()) < 0.35:
        enc.stdin.write(prev_out.tobytes()); reused += 1; n += 1; prev_sg = sg; continue
    o = cartoon(img, small); prev_out = o; prev_sg = sg
    enc.stdin.write(o.tobytes()); n += 1
    if n % 100 == 0:
        print(n, '/', total, round(time.time() - t0, 1), 's', flush=True)
while n < total and prev_out is not None:
    enc.stdin.write(prev_out.tobytes()); n += 1
dec.stdout.close(); dec.wait(); enc.stdin.close(); enc.wait()
print(out, n, 'frames reused', reused, round(time.time() - t0, 1), 's', flush=True)
if n < total or enc.returncode != 0:
    sys.exit(1)
