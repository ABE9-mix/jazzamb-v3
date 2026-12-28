/* ==========================================================================
   AmpAnim — Juke 新版介绍页 WebGL 运行时
   --------------------------------------------------------------------------
   window.AmpAnim.mount(canvas, { url, env, onReady, onError })
   window.AmpAnim.setFrame(f)     f = 1..96（24fps，同步渲染）
   window.AmpAnim.scrub(p)        p = 0..1 → frame 1..96
   --------------------------------------------------------------------------
   · 纯按帧渲染，不自动启动 rAF；canvas 透明（alpha:true, clear alpha 0），页面深色底/渐变
     透过透明区域露出，地面/背景氛围由 3D 烘焙地面 quad 叠在页面底色上。
   · GLB 的相机/面光空节点动画都挂在同一个 AnimationMixer 上，逐帧 mixer.setTime() 后把 GLB
     相机的世界位姿拷给渲染相机，保证相机曲线与 Blender 一致（16:10 视口 = Blender 16:9 画面居中裁切）。
   · 主渲染路径 —— Cycles 全光照 VDTM 烘焙（docs/assets/models/bake/，scripts/blend_bake_cycles.py）：
     把 功放.blend 里 4 盏面光的直接照明/高光/阴影、金属本色与视角相关反射、地面灯池与柔影，
     沿相机动画逐关键帧用 Cycles 渲染（AgX）后反投影进 AOBake UV 布局的 6 套贴图 + 1 套地面贴图。
     运行时按逐帧 LUT 在相邻两套间混合（还原 1..96 的灯光动画），用无光照材质直通显示
     （合成 pass 跳过 ACES，只做曝光 + sRGB 编码），等效关闭自建 PBR 灯组。
     · 渐进加载：首屏只加载 manifest/uv + 当前帧必需套件（frame 1 → a 套）+ GLB，不请求 HDRI、
       不建 PBR 灯组/阴影贴图；ready 出首帧后其余套件按网络分档后台加载并预上传：
       强网（4g/未知）4 并发补齐全部；3g 2 并发；弱网（2g/slow-2g/saveData/低 downlink）
       不主动跑后台，只按当前帧窗口（当前套 + 下一套）1 并发预取，setFrame/scrub 进入新区间再取。
       到达后自动合并替换；未加载套件按中心帧距离用最近已加载套替代（权重不变，等价归一到可用套）。
       贴图为 WebP（q90，原 JPG 已由 scripts/perfassets_bake_webp.py 转换并改写 bake_index.json）。
     · 加载容错：GLB / bake manifest / uv / HDRI 走带超时的小退避重试（2 次，5xx/网络错误/超时），
       烘焙贴图首屏重试 2 次、后台重试 1 次；耗尽后后台贴图按缺套顶替，首屏全失败才退回 PBR。
     · 贴图各向异性 8x（min(8, maxAnisotropy)）+ 三线性 mipmap，保证低俯角首屏清晰。
     · 自适应 DPR：连续 3 帧渲染耗时超预算（同步 >48ms 或 rAF 出帧间隔 >46ms）时按
       2.0→1.5→1.25→1.0 阶梯降一档并重绘；正常机器不触发，opts.dpr 显式指定时默认不启用。
     · LOD 层（bake 主路径）：先加载 1/4 线性尺寸的 bake_lod/ 贴图（~26KB/套）+ 剥掉内嵌图的
       amp_anim_lod.glb（0.86MB）快速出可用画面 → ready；HD 随后后台逐套无缝替换（level 1→2）。
       opts.lod === false 关闭（回到原 HD 首屏路径）。bakeStats().lod 报告 LOD 状态。
   · 降级路径（bake 资源不可用 / opts.bake === false）：HDRI(PMREM) + 6 盏 RectAreaLight + 2 盏
     方向光 + Cycles 烘焙 AO（docs/assets/models/ao/）→ ACES + Bloom，即上一版实现。
   ========================================================================== */
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { HDRLoader } from 'three/examples/jsm/loaders/HDRLoader.js';
import { RectAreaLightUniformsLib } from 'three/examples/jsm/lights/RectAreaLightUniformsLib.js';
import { FullScreenQuad } from 'three/examples/jsm/postprocessing/Pass.js';

/* ------------------------------ 常量 / 调色板 ------------------------------ */
const FPS = 24;
const FRAME0 = 1;
const FRAME1 = 96;
const DPR_CAP = 2;                 // 高 DPR 屏封顶 2x
const DPR_MIN = 1.5;               // 1x 屏超采样 1.5x，压住高光锯齿
const NARROW_REF_ASPECT = 1.6;     // 窄于 16:10 时按水平视场等比放大垂直 FOV
const DEFAULT_URL = 'assets/models/amp_anim.glb';
const DEFAULT_ENV = 'assets/env/studio_small_08_1k.hdr';

/* 首次加载 / 渐进加载 / 自适应清晰度 */
const BAKE_FIRST_CONCURRENCY = 8;    // 首屏必需套件：8 并发，尽快出首帧
const BAKE_BG_CONCURRENCY = 4;       // 强网：其余套件 ready 后后台 4 并发渐进加载（不抢首屏带宽）
const BAKE_BG_CONCURRENCY_MED = 2;   // 中等网络（3g / downlink 1.5–5Mbps）：降并发，仍按序补齐
const BAKE_BG_CONCURRENCY_WEAK = 1;  // 弱网（2g/slow-2g / saveData / downlink<1.5）：暂停后台，只按当前帧窗口预取
/* LOD 层（bake_lod/ 1/4 线性尺寸贴图 + amp_anim_lod.glb）：慢的时候先快速出可用画面，HD 后台逐套无缝替换 */
const BAKE_LOD_FIRST_CONCURRENCY = 8;  // 首屏必需套件的 LOD 贴图：8 并发（约 26KB/套）
const BAKE_LOD_BG_CONCURRENCY = 6;     // 其余套件 LOD 补量：不分网速档，全速补齐（页面门禁读 d/e 的 status）
const BAKE_LOD_URGENT_SETS = ['d', 'e'];  // 页面启动门禁关心 d/e：LOD 补量排最前
/* 资源请求重试（GitHub Pages 偶发 5xx / 断流 / 超时）：首屏关键资源 2 次退避重试，不因一次失败直接降级 */
const LOAD_RETRY_MAX = 2;
const LOAD_RETRY_DELAYS = [250, 750];
const LOAD_TIMEOUT_MS = 15000;
const GLB_TIMEOUT_MS = 25000;
const TEX_RETRY_BG = 1;              // 后台烘焙贴图：失败重试 1 次，仍失败才按缺套顶替
const ADAPTIVE_SLOW_MS = 48;         // renderNow 同步耗时超过该值记一次慢帧
const ADAPTIVE_PAINT_SLOW_MS = 46;   // rAF 实际出帧间隔超过该值记一次慢帧（≈20fps 以下）
const ADAPTIVE_PAINT_FAST_MS = 30;   // 低于该值清零（30Hz 显示器 33ms 不会误触发）
const ADAPTIVE_SLOW_STREAK = 3;      // 连续 3 次慢帧 → DPR 降一档
const ADAPTIVE_STEPS = [2.0, 1.5, 1.25, 1.0]; // DPR 降级阶梯（只降不升，避免抖动）

/* ==========================================================================
   轨道相机表（由 scripts/blend_camera_orbit.py 生成，与烘焙用 功放.blend / 功放_ao.blend 的新相机动画一致）
   --------------------------------------------------------------------------
   旧 GLB 相机动画（未改动 amp_anim.glb）速度双峰、非圆弧；这里用解析轨道逐帧采样表覆盖 GLB 相机位姿：
   96 帧 × [px, py, pz, qx, qy, qz, qw]，glTF/three 世界坐标（Y-up），相机本地 -Z 前向 / +Y 上。
   ========================================================================== */
/* ORBIT_CAM_BEGIN */
const ORBIT_CAM = [
  0.00000, 0.76870, 3.70290, -0.077936, 0.000000, 0.000000, 0.996958,
  0.00003, 0.76870, 3.70290, -0.077937, 0.000005, 0.000000, 0.996958,
  0.00022, 0.76870, 3.70290, -0.077941, 0.000038, 0.000003, 0.996958,
  0.00072, 0.76870, 3.70290, -0.077953, 0.000125, 0.000010, 0.996957,
  0.00167, 0.76870, 3.70290, -0.077976, 0.000292, 0.000023, 0.996955,
  0.00322, 0.76870, 3.70290, -0.078012, 0.000560, 0.000044, 0.996952,
  0.00547, 0.76870, 3.70290, -0.078064, 0.000951, 0.000074, 0.996948,
  0.00854, 0.76870, 3.70289, -0.078135, 0.001484, 0.000116, 0.996942,
  0.01254, 0.76870, 3.70288, -0.078227, 0.002176, 0.000171, 0.996933,
  0.01755, 0.76870, 3.70286, -0.078340, 0.003043, 0.000239, 0.996922,
  0.02367, 0.76870, 3.70282, -0.078477, 0.004099, 0.000323, 0.996907,
  0.03097, 0.76870, 3.70277, -0.078639, 0.005358, 0.000423, 0.996889,
  0.03952, 0.76870, 3.70269, -0.078827, 0.006832, 0.000540, 0.996865,
  0.04938, 0.76870, 3.70256, -0.079042, 0.008529, 0.000676, 0.996835,
  0.06061, 0.76870, 3.70239, -0.079282, 0.010459, 0.000832, 0.996797,
  0.07324, 0.76870, 3.70215, -0.079550, 0.012630, 0.001008, 0.996750,
  0.08731, 0.76870, 3.70183, -0.079845, 0.015047, 0.001205, 0.996693,
  0.10286, 0.76870, 3.70140, -0.080167, 0.017716, 0.001425, 0.996623,
  0.11991, 0.76870, 3.70084, -0.080514, 0.020640, 0.001668, 0.996538,
  0.13846, 0.76870, 3.70012, -0.080887, 0.023823, 0.001934, 0.996437,
  0.15853, 0.76870, 3.69921, -0.081285, 0.027266, 0.002224, 0.996315,
  0.18013, 0.76870, 3.69807, -0.081706, 0.030970, 0.002540, 0.996172,
  0.20323, 0.76870, 3.69667, -0.082150, 0.034932, 0.002881, 0.996003,
  0.22784, 0.76870, 3.69496, -0.082615, 0.039154, 0.003248, 0.995807,
  0.25392, 0.76870, 3.69288, -0.083101, 0.043631, 0.003642, 0.995579,
  0.28146, 0.76870, 3.69038, -0.083605, 0.048359, 0.004062, 0.995317,
  0.31042, 0.76871, 3.68740, -0.084127, 0.053334, 0.004509, 0.995016,
  0.34075, 0.76871, 3.68388, -0.084665, 0.058552, 0.004984, 0.994675,
  0.37241, 0.76872, 3.67974, -0.085219, 0.064004, 0.005486, 0.994289,
  0.40533, 0.76874, 3.67491, -0.085786, 0.069683, 0.006015, 0.993856,
  0.43947, 0.76876, 3.66930, -0.086367, 0.075581, 0.006571, 0.993371,
  0.47473, 0.76880, 3.66283, -0.086960, 0.081690, 0.007155, 0.992831,
  0.51105, 0.76885, 3.65541, -0.087566, 0.087998, 0.007766, 0.992234,
  0.54833, 0.76893, 3.64694, -0.088184, 0.094496, 0.008404, 0.991576,
  0.58648, 0.76904, 3.63734, -0.088817, 0.101172, 0.009069, 0.990855,
  0.62539, 0.76921, 3.62651, -0.089463, 0.108014, 0.009760, 0.990068,
  0.66494, 0.76944, 3.61433, -0.090127, 0.115010, 0.010478, 0.989212,
  0.70502, 0.76976, 3.60073, -0.090810, 0.122146, 0.011224, 0.988285,
  0.74550, 0.77020, 3.58560, -0.091517, 0.129409, 0.011996, 0.987286,
  0.78623, 0.77078, 3.56885, -0.092254, 0.136786, 0.012795, 0.986213,
  0.82708, 0.77157, 3.55039, -0.093025, 0.144262, 0.013624, 0.985063,
  0.86788, 0.77260, 3.53014, -0.093840, 0.151822, 0.014481, 0.983837,
  0.90850, 0.77393, 3.50803, -0.094709, 0.159453, 0.015370, 0.982532,
  0.94876, 0.77565, 3.48398, -0.095641, 0.167139, 0.016293, 0.981148,
  0.98850, 0.77782, 3.45795, -0.096651, 0.174866, 0.017251, 0.979685,
  1.02756, 0.78056, 3.42990, -0.097754, 0.182618, 0.018250, 0.978142,
  1.06577, 0.78396, 3.39978, -0.098966, 0.190382, 0.019294, 0.976518,
  1.10297, 0.78814, 3.36759, -0.100308, 0.198140, 0.020389, 0.974814,
  1.13899, 0.79324, 3.33333, -0.101800, 0.205880, 0.021539, 0.973029,
  1.17367, 0.79940, 3.29702, -0.103466, 0.213586, 0.022755, 0.971163,
  1.20687, 0.80678, 3.25869, -0.105331, 0.221243, 0.024044, 0.969216,
  1.23844, 0.81553, 3.21840, -0.107421, 0.228836, 0.025416, 0.967186,
  1.26825, 0.82581, 3.17621, -0.109766, 0.236351, 0.026882, 0.965074,
  1.29617, 0.83780, 3.13223, -0.112393, 0.243773, 0.028455, 0.962877,
  1.32212, 0.85167, 3.08655, -0.115333, 0.251088, 0.030146, 0.960596,
  1.34598, 0.86756, 3.03930, -0.118614, 0.258281, 0.031971, 0.958227,
  1.36770, 0.88565, 2.99062, -0.122264, 0.265338, 0.033943, 0.955770,
  1.38721, 0.90605, 2.94068, -0.126311, 0.272244, 0.036075, 0.953219,
  1.40448, 0.92890, 2.88964, -0.130777, 0.278985, 0.038382, 0.950574,
  1.41950, 0.95429, 2.83769, -0.135682, 0.285547, 0.040876, 0.947830,
  1.43227, 0.98228, 2.78502, -0.141043, 0.291916, 0.043570, 0.944983,
  1.44281, 1.01292, 2.73185, -0.146867, 0.298079, 0.046472, 0.942029,
  1.45118, 1.04619, 2.67838, -0.153155, 0.304022, 0.049589, 0.938965,
  1.45744, 1.08205, 2.62483, -0.159904, 0.309733, 0.052926, 0.935786,
  1.46167, 1.12043, 2.57143, -0.167096, 0.315201, 0.056482, 0.932490,
  1.46399, 1.16119, 2.51839, -0.174707, 0.320415, 0.060252, 0.929076,
  1.46451, 1.20415, 2.46595, -0.182701, 0.325367, 0.064227, 0.925544,
  1.46337, 1.24911, 2.41431, -0.191034, 0.330051, 0.068393, 0.921897,
  1.46072, 1.29579, 2.36369, -0.199650, 0.334463, 0.072729, 0.918142,
  1.45672, 1.34389, 2.31430, -0.208485, 0.338601, 0.077211, 0.914288,
  1.45153, 1.39309, 2.26633, -0.217469, 0.342467, 0.081810, 0.910346,
  1.44533, 1.44300, 2.21996, -0.226523, 0.346068, 0.086494, 0.906335,
  1.43829, 1.49324, 2.17537, -0.235587, 0.349420, 0.091236, 0.902264,
  1.43060, 1.54341, 2.13272, -0.244671, 0.352565, 0.096049, 0.898114,
  1.42243, 1.59308, 2.09214, -0.253780, 0.355548, 0.100945, 0.893863,
  1.41394, 1.64184, 2.05376, -0.262889, 0.358405, 0.105925, 0.889503,
  1.40530, 1.68927, 2.01768, -0.271956, 0.361164, 0.110980, 0.885033,
  1.39667, 1.73499, 1.98400, -0.280919, 0.363848, 0.116088, 0.880467,
  1.38818, 1.77862, 1.95277, -0.289705, 0.366469, 0.121220, 0.875830,
  1.37996, 1.81983, 1.92405, -0.298232, 0.369035, 0.126336, 0.871154,
  1.37213, 1.85832, 1.89785, -0.306419, 0.371545, 0.131391, 0.866486,
  1.36478, 1.89385, 1.87419, -0.314182, 0.373993, 0.136332, 0.861877,
  1.35800, 1.92623, 1.85303, -0.321448, 0.376363, 0.141105, 0.857386,
  1.35183, 1.95530, 1.83435, -0.328151, 0.378639, 0.145650, 0.853074,
  1.34633, 1.98100, 1.81809, -0.334234, 0.380794, 0.149910, 0.849005,
  1.34152, 2.00331, 1.80414, -0.339658, 0.382805, 0.153830, 0.845239,
  1.33741, 2.02227, 1.79242, -0.344396, 0.384641, 0.157358, 0.841832,
  1.33398, 2.03799, 1.78278, -0.348436, 0.386277, 0.160453, 0.838831,
  1.33122, 2.05063, 1.77509, -0.351782, 0.387688, 0.163083, 0.836272,
  1.32907, 2.06042, 1.76916, -0.354454, 0.388860, 0.165232, 0.834176,
  1.32748, 2.06764, 1.76481, -0.356488, 0.389781, 0.166900, 0.832545,
  1.32639, 2.07260, 1.76183, -0.357934, 0.390457, 0.168107, 0.831364,
  1.32571, 2.07568, 1.75998, -0.358866, 0.390903, 0.168894, 0.830593,
  1.32535, 2.07730, 1.75901, -0.359374, 0.391151, 0.169326, 0.830169,
  1.32522, 2.07791, 1.75865, -0.359572, 0.391249, 0.169496, 0.830002,
  1.32520, 2.07800, 1.75860, -0.359602, 0.391264, 0.169522, 0.829977
];
/* ORBIT_CAM_END */

const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const perfNow = () => ((typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now());

/* 曝光 / 环境 */
const LOOK = {
  exposure: 1.14,          // 接入 Cycles AO 后整体略微提亮，补回 AO 压掉的中间调，同时保留缝隙暗部对比
  envIntensity: 0.55,
  envRotation: -0.45,      // 让 HDRI 的主柔光落在机身左前，frame 1 顶面出现柔和渐变
  /* 后期：自建轻量管线（HDR 离屏 → 两级高光 Bloom → ACES + 轻微 S 曲线），保留 alpha */
  post: true,
  bloomThreshold: 1.10,    // 线性 HDR 阈值：只让真正的镜面高光/镀铬件泛光
  bloomKnee: 0.42,
  bloomStrength: 0.14,
  bloomNarrow: 0.70,
  bloomWide: 0.30,
  curve: 0.18,
  saturation: 1.04,
  /* Cycles 全光照 VDTM 烘焙（docs/assets/models/bake/，由 GLB 同目录的 bake/ 子目录加载）
     Blender 里 4 盏面光 + 全部金属高光/阴影/灯光动画按相机路径逐关键帧渲染（AgX），
     反投影进 AOBake UV 布局的多套贴图；运行时按逐帧 LUT 在相邻套件间混合，以无光照直通方式显示。 */
  bake: true,
  bakeLod: true,             // LOD 层：bake_lod/ 1/4 线性尺寸贴图先出，HD 后台逐套无缝替换（opts.lod === false 可关）
  bakeExposure: 1.0,         // 烘焙直通模式的线性曝光系数（1.0 = 贴图原值）
  bakeBloomThreshold: 0.55,  // 线性阈值：烘焙贴图里亮部（高光）才泛光
  bakeBloomKnee: 0.35,
  bakeBloomStrength: 0.08,
  bakeBloomNarrow: 0.70,
  bakeBloomWide: 0.30,
  bakeCurve: 0.0,            // 烘焙直通不做 S 曲线/调色，保持 AgX 原貌（保留 0/1）
  bakeSaturation: 1.0,
  /* 降级路径：Cycles 烘焙 AO（docs/assets/models/ao/）+ 自建 PBR 灯组 */
  ao: true,
  aoIntensity: 1.0,        // aoMapIntensity：环境(IBL)漫反射/高光遮蔽
  aoDirectDiffuse: 0.95,   // 直接光漫反射额外乘的 AO 权重（0 = 只走 three 原生 aoMap，1 = 完全按 AO 衰减）
  aoDirectSpecular: 0.55,  // 直接光高光额外乘的 AO 权重（比漫反射轻，保住金属高光带）
};

/* 灯光：冷白主光 + 顶部条灯 + 右侧冷轮廓 + 后低位长条反射 + 左后暖色轮廓 + 前脸条形补光 */
const LIGHT_RIG = {
  keySoft:   { color: 0xeef3ff, intensity: 3.2,  w: 3.0,  h: 1.6,  pos: [-2.2, 3.0, 2.8],  target: [0.0, 0.15, 0.0] },
  topStrip:  { color: 0xffffff, intensity: 14.0, w: 4.8,  h: 0.25, pos: [0.1, 3.6, -0.6],   target: [0.0, 0.16, 0.05] },
  rimCool:   { color: 0x8fb8ff, intensity: 9.0,  w: 0.42, h: 3.2,  pos: [3.1, 1.6, -1.5],   target: [0.0, 0.15, 0.05] },
  /* 放在机身后方低位的长条柔光：frame 1 低机位时在顶面形成一条高级的银蓝反射带 */
  rearSheen: { color: 0xdbe6ff, intensity: 1.9,  w: 3.0,  h: 0.5,  pos: [0.45, 1.15, -4.2], target: [0.0, 0.20, 0.10] },
  /* 左后低位窄暖光：只在 frame 72/96 的左后顶面留下克制的香槟色反光 */
  warmKicker:{ color: 0xffb060, intensity: 3.6,  w: 0.22, h: 0.9,  pos: [-2.8, 1.15, -2.0], target: [0.0, 0.15, 0.05] },
  /* 前脸左前方的竖向条灯：给上前面板一条柔和的横向高光，并让旋钮圆柱左缘有反光 */
  frontFill: { color: 0xe6efff, intensity: 4.2,  w: 0.45, h: 1.6,  pos: [-0.5, 0.9, 3.8],   target: [0.2, 0.14, 0.30] },
};
const DIR_LIGHTS = {
  key:  { color: 0xfff2df, intensity: 1.2,  pos: [-2.4, 4.2, 2.6] },
  fill: { color: 0x95b6ff, intensity: 0.22, pos: [2.4, 1.0, 2.8] },
};

/* ------------------------------ 公开 API ------------------------------ */
const api = {
  ready: false,
  mounting: false,
  frame: FRAME0,
  progress: 0,
  error: null,
  animations: [],
  mount,
  setFrame,
  scrub,
  scrubProgress: scrub,   // 旧名兼容
  setTime,
  dispose,
};

let current = null;        // 当前实例
let pendingFrame = FRAME0; // 加载完成前页面请求过的帧
let rectLibReady = false;
const _qOrbitA = new THREE.Quaternion();
const _qOrbitB = new THREE.Quaternion();

/* ==========================================================================
   mount
   ========================================================================== */
function mount(canvas, opts) {
  opts = opts || {};
  if (!canvas || typeof canvas.getContext !== 'function') {
    fail(null, opts, new Error('AmpAnim.mount: 需要传入 canvas 元素'));
    return api;
  }
  if (current) {
    const prev = current;
    disposeCtx(prev);
  }

  pendingFrame = FRAME0;
  api.ready = false;
  api.mounting = true;
  api.frame = FRAME0;
  api.progress = 0;
  api.error = null;
  api.animations = [];

  const ctx = {
    canvas,
    opts,
    disposed: false,
    failed: false,
    ready: false,
    frame: FRAME0,
    width: 1,
    height: 1,
    dpr: 1,
    renderer: null,
    scene: null,
    camera: null,
    camNode: null,
    root: null,
    mixer: null,
    actions: [],
    maxDur: (FRAME1 / FPS),
    lights: {},
    materials: new Map(),
    ground: null,
    envRT: null,
    post: null,
    ro: null,
    onWinResize: null,
    /* Cycles AO 侧车：{ manifest, uv: Float32Array, textures: Map<材质名, Texture> }（降级路径用） */
    ao: null,
    aoByMaterial: new Map(),
    aoApplied: 0,
    /* Cycles 全光照 VDTM 烘焙：{ manifest, uv, sets:[{name, frames, textures}], lut, weights, ... } */
    bake: null,
    bakeActive: false,
    bakeMats: [],
    bakeBinds: [],
    bakeFloor: null,
    bakeApplied: 0,
    contactShadow: null,
    shadowCatcher: null,
    /* 首次加载分段时间戳（performance.now 相对 boot 开始，ms） */
    perf: null,
    /* 自适应 DPR：{ enabled, baseDpr, dpr, slowStreak, paintStreak, frames, drops, ... } */
    adaptive: null,
    _adaptHold: false,
    _paintRaf: 0,
  };
  current = ctx;
  api._debug = { ctx };

  boot(ctx);
  return api;
}

function fail(ctx, opts, err) {
  if (ctx) {
    if (ctx.failed || ctx.disposed) return;
    ctx.failed = true;
  }
  const e = err instanceof Error ? err : new Error(String(err || 'AmpAnim mount failed'));
  api.ready = false;
  api.mounting = false;
  api.error = e.message || String(e);
  if (opts && typeof opts.onError === 'function') {
    try { opts.onError(e); } catch (_) { /* 用户回调异常不覆盖原始错误 */ }
  }
  window.dispatchEvent(new CustomEvent('ampanim-error', { detail: e }));
}

/* ==========================================================================
   加载容错（GitHub Pages 偶发 5xx / 连接重置 / 超时）：小退避重试，不因单次失败永久降级
   ========================================================================== */
function retryWait(attempt) {
  const ms = LOAD_RETRY_DELAYS[Math.min(Math.max(0, attempt - 1), LOAD_RETRY_DELAYS.length - 1)];
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function isRetryableStatus(status) {
  return status === 408 || status === 425 || status === 429 || status === 500 || status === 502 || status === 503 || status === 504;
}

/* fetch + 超时 + 对 5xx/网络错误/超时做退避重试；404/403 等永久错误立即失败。
   as: 'json' | 'arrayBuffer' */
async function fetchWithRetry(url, opts) {
  opts = opts || {};
  const retries = opts.retries != null ? opts.retries : LOAD_RETRY_MAX;
  const timeoutMs = opts.timeoutMs || LOAD_TIMEOUT_MS;
  const label = opts.label || 'resource';
  const as = opts.as || 'json';
  let lastErr = null;
  for (let attempt = 0; attempt <= retries; attempt++) {
    if (attempt > 0) await retryWait(attempt);
    const ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    let timer = 0;
    if (ctrl) timer = setTimeout(() => { try { ctrl.abort(); } catch (_) {} }, timeoutMs);
    try {
      const res = await fetch(url, ctrl ? { signal: ctrl.signal } : undefined);
      if (!res.ok) {
        const err = new Error(label + ' HTTP ' + res.status);
        err.status = res.status;
        if (!isRetryableStatus(res.status)) { err.permanent = true; throw err; }
        lastErr = err;
      } else {
        if (as === 'arrayBuffer') return await res.arrayBuffer();
        return await res.json();
      }
    } catch (err) {
      if (err && err.permanent) throw err;
      lastErr = err && err.name === 'AbortError' ? new Error(label + ' timeout') : err;
    } finally {
      if (timer) clearTimeout(timer);
    }
  }
  throw lastErr || new Error(label + ' failed');
}

/* GLB：先带超时/重试取回 ArrayBuffer，再交给 GLTFLoader 解析（不重复发请求） */
async function loadGltfResilient(loader, url) {
  const abs = new URL(url, window.location.href).href;
  const basePath = abs.slice(0, abs.lastIndexOf('/') + 1);
  const buf = await fetchWithRetry(abs, {
    as: 'arrayBuffer', label: 'amp_anim.glb', retries: LOAD_RETRY_MAX, timeoutMs: GLB_TIMEOUT_MS,
  });
  if (typeof loader.parseAsync === 'function') return await loader.parseAsync(buf, basePath);
  return await new Promise((resolve, reject) => loader.parse(buf, basePath, resolve, reject));
}

/* 通用 loader.loadAsync 重试（降级路径 HDRI 等） */
async function loadWithRetry(loader, url, label, retries) {
  const n = retries != null ? retries : LOAD_RETRY_MAX;
  let lastErr = null;
  for (let attempt = 0; attempt <= n; attempt++) {
    if (attempt > 0) await retryWait(attempt);
    try {
      return await loader.loadAsync(url);
    } catch (err) {
      lastErr = err;
    }
  }
  throw lastErr || new Error(label + ' failed');
}

/* ==========================================================================
   启动：渲染器 / 场景 → GLB + 烘焙首屏套件并行 → 搭场景 → 预热 → 首帧 → ready
   · 烘焙主路径：只加载 manifest/uv + 首屏所需套件（frame 1 → a 套）+ GLB；
     不请求 HDRI、不做 PMREM、不建 PBR 灯组、不开阴影贴图；其余套件 ready 后后台低并发渐进加载。
   · 降级路径（opts.bake === false / 烘焙资源不可用）：HDRI + PMREM + AO + PBR 灯组 + 阴影。
   ========================================================================== */
async function boot(ctx) {
  const { canvas, opts } = ctx;
  ctx.perf = { t0: perfNow(), marks: {} };

  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({
      canvas,
      antialias: true,
      alpha: true,
      premultipliedAlpha: false,
      powerPreference: 'high-performance',
    });
  } catch (err) {
    fail(ctx, opts, err);
    return;
  }
  ctx.renderer = renderer;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = LOOK.exposure;
  /* 烘焙主路径用不到阴影贴图；只有走 PBR 降级分支时才打开 */
  renderer.shadowMap.enabled = false;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.setClearColor(0x000000, 0);
  if (opts.background) {
    const bg = new THREE.Color(opts.background);
    renderer.setClearColor(bg, 1);
  }
  ctx.perf.marks.renderer = +(perfNow() - ctx.perf.t0).toFixed(1);

  const scene = new THREE.Scene();
  ctx.scene = scene;
  const camera = new THREE.PerspectiveCamera(22.9, 1, 0.05, 200);
  ctx.camera = camera;

  /* 尺寸与 DPR 先就位，保证加载期间也有合理缓冲区 */
  const baseDpr = resolveBaseDpr(ctx);
  ctx.adaptive = {
    /* 默认（未显式传 opts.dpr）开启；显式 opts.dpr 时保持固定像素比，opts.adaptiveDpr 可强制开/关 */
    enabled: opts.adaptiveDpr === true || (opts.adaptiveDpr !== false && opts.dpr == null),
    baseDpr: baseDpr,
    dpr: null,              // 降档后的当前 DPR（null = 跟随 baseDpr）
    slowStreak: 0,          // 同步 renderNow 连续慢帧
    paintStreak: 0,         // rAF 实际出帧间隔连续慢帧
    frames: 0,
    paintSamples: 0,
    paintPending: false,
    drops: [],
    lastSyncMs: 0,
    lastPaintMs: 0,
  };
  const dpr = resolveDpr(ctx);
  ctx.dpr = dpr;
  ctx.width = Math.max(1, canvas.clientWidth || window.innerWidth || 1);
  ctx.height = Math.max(1, canvas.clientHeight || window.innerHeight || 1);
  renderer.setPixelRatio(dpr);
  renderer.setSize(ctx.width, ctx.height, false);

  const gltfLoader = new GLTFLoader();
  const hdrLoader = new HDRLoader();
  const url = opts.url || DEFAULT_URL;
  const envUrl = opts.env || DEFAULT_ENV;
  const maxAniso = Math.min(8, renderer.capabilities.getMaxAnisotropy());

  /* 全光照烘焙（VDTM）只先加载 manifest/uv + 首屏所需套件，与 GLB 并行；
     HDRI 在烘焙主路径完全不请求，只有明确关闭烘焙或烘焙失败走 PBR 降级时才加载。 */
  const bakeWanted = LOOK.bake && opts.bake !== false;
  const bakeBase = bakeWanted ? resolveAssetBase(url, opts, 'bake', 'bakeBase') : null;
  const bakeLodWanted = bakeWanted && LOOK.bakeLod !== false && opts.lod !== false;
  const bakeLodBase = bakeLodWanted ? resolveAssetBase(url, opts, 'bake_lod', 'bakeLodBase') : null;
  const bakeTask = bakeWanted
    ? loadBakeAssets(bakeBase, {
        initialFrame: clamp(pendingFrame, FRAME0, FRAME1),
        maxAniso: maxAniso,
        renderer: renderer,
        ctx: ctx,
        lodBase: bakeLodBase,
      }).catch((err) => {
        console.warn('[AmpAnim] 全光照烘焙资源不可用，退回 AO+PBR：' + ((err && err.message) || err));
        return null;
      })
    : Promise.resolve(null);
  /* 明确关闭烘焙时，HDRI 仍与 GLB 并行（保持旧降级路径的加载速度） */
  let hdrPromise = null;
  if (!bakeWanted) {
    hdrPromise = loadWithRetry(hdrLoader, envUrl, 'env.hdr');
    hdrPromise.catch(() => { /* 错误在下面 await 时处理，避免未处理拒绝 */ });
  }

  let gltf, bake, hdr = null;
  let gltfFromLod = false;
  try {
    /* 烘焙主路径用不上 GLB 内嵌的 18 张 metallicRoughness PNG（材质全被烘焙贴图替换）：
       先取 amp_anim_lod.glb（剥掉 1.0MB 内嵌图，~0.86MB），失败则回退原 GLB。 */
    let gltfTask;
    if (bakeLodWanted) {
      gltfTask = loadGltfResilient(gltfLoader, lodModelUrl(url)).then((g) => { gltfFromLod = true; return g; })
        .catch((err) => {
          console.warn('[AmpAnim] amp_anim_lod.glb 不可用，回退原 GLB：' + ((err && err.message) || err));
          return loadGltfResilient(gltfLoader, url);
        });
    } else {
      gltfTask = loadGltfResilient(gltfLoader, url);
    }
    const [g, b] = await Promise.all([gltfTask, bakeTask]);
    gltf = g;
    bake = b;
  } catch (err) {
    fail(ctx, opts, err);
    return;
  }
  if (!bake && gltfFromLod) {
    /* 烘焙失败 → 走 PBR 降级：LOD GLB 已剥掉金属度/粗糙度贴图，重载原 GLB 保证降级画面不变 */
    try { gltf = await loadGltfResilient(gltfLoader, url); } catch (err) { fail(ctx, opts, err); return; }
  }
  if (ctx.disposed) { disposeBakeAssets(bake); return; }
  ctx.perf.marks.modelAndBake = +(perfNow() - ctx.perf.t0).toFixed(1);
  ctx.perf.gltfAnimations = gltf.animations ? gltf.animations.length : 0;

  ctx.bake = bake || null;
  ctx.bakeActive = !!(bake && bake.sets && bake.sets.length);

  if (ctx.bakeActive) {
    /* 烘焙直通显示：无光照材质不需要 HDRI / PMREM / 灯组 / 阴影；
       曝光用 bakeExposure（合成 pass 直接线性→sRGB，不再 ACES） */
    renderer.toneMappingExposure = LOOK.bakeExposure;
    ctx.perf.mode = 'bake';
  } else {
    ctx.perf.mode = 'pbr';

    /* ---------------- HDRI → PMREM 环境反射（仅降级路径） ---------------- */
    try {
      hdr = hdrPromise ? await hdrPromise : await loadWithRetry(hdrLoader, envUrl, 'env.hdr');
    } catch (err) {
      fail(ctx, opts, err);
      return;
    }
    if (ctx.disposed) { if (hdr && hdr.dispose) hdr.dispose(); return; }

    const aoWanted = LOOK.ao && opts.ao !== false;
    if (aoWanted) {
      try {
        const ao = await loadAoAssets(resolveAssetBase(url, opts, 'ao', 'aoBase'));
        if (ctx.disposed) { disposeAoAssets(ao); return; }
        ctx.ao = ao;
      } catch (err) {
        console.warn('[AmpAnim] AO 资源不可用，跳过 AO：' + ((err && err.message) || err));
        ctx.ao = null;
      }
    }

    try {
      const pmrem = new THREE.PMREMGenerator(renderer);
      pmrem.compileEquirectangularShader();
      hdr.mapping = THREE.EquirectangularReflectionMapping;
      const envRT = pmrem.fromEquirectangular(hdr);
      ctx.envRT = envRT;
      scene.environment = envRT.texture;
      scene.environmentIntensity = LOOK.envIntensity;
      scene.environmentRotation.set(0, LOOK.envRotation, 0);
      hdr.dispose();
      pmrem.dispose();
    } catch (err) {
      fail(ctx, opts, err);
      return;
    }
    renderer.shadowMap.enabled = true;
  }
  ctx.perf.marks.envAndAo = +(perfNow() - ctx.perf.t0).toFixed(1);

  /* ---------------- 模型 / 相机 / 动画 / 场景对象 ---------------- */
  try {
    setupModel(ctx, gltf);
    if (ctx.bakeActive) {
      setupBakeFloor(ctx);
    } else {
      setupLights(ctx);
      setupGround(ctx);
    }
    setupGroundTitle(ctx);
    if (LOOK.post && ctx.opts.post !== false) setupPost(ctx);
  } catch (err) {
    fail(ctx, opts, err);
    return;
  }
  ctx.perf.marks.sceneSetup = +(perfNow() - ctx.perf.t0).toFixed(1);

  /* ---------------- 尺寸监听 ---------------- */
  ctx.onWinResize = () => resize(ctx);
  window.addEventListener('resize', ctx.onWinResize, { passive: true });
  if (typeof ResizeObserver !== 'undefined') {
    ctx.ro = new ResizeObserver(() => resize(ctx));
    ctx.ro.observe(canvas);
  }

  /* 尺寸/RT 就位后预热材质编译：支持 KHR_parallel_shader_compile 时用 compileAsync 异步编译
     （带 2.5s 兜底，避免驱动异常拖死 ready）；否则同步 compile（先自己探测扩展，避免 three 打告警） */
  resize(ctx, true);
  try {
    const canAsync = typeof renderer.compileAsync === 'function' &&
      !!(renderer.extensions && typeof renderer.extensions.has === 'function' && renderer.extensions.has('KHR_parallel_shader_compile'));
    if (canAsync) {
      await Promise.race([
        renderer.compileAsync(scene, camera),
        new Promise((resolve) => setTimeout(resolve, 2500)),
      ]);
    } else {
      renderer.compile(scene, camera);
    }
  } catch (err) {
    console.warn('[AmpAnim] shader 预热跳过：' + ((err && err.message) || err));
  }
  if (ctx.disposed) return;
  ctx.perf.marks.compileDone = +(perfNow() - ctx.perf.t0).toFixed(1);

  /* 先摆好首帧，再一次性置 ready / 调 onReady；画面已经画出来 */
  ctx.ready = true;
  ctx.frame = clamp(pendingFrame, FRAME0, FRAME1);
  renderNow(ctx, ctx.frame);
  ctx.perf.marks.firstFrame = +(perfNow() - ctx.perf.t0).toFixed(1);

  /* 首帧渲染完再启动其余烘焙套件的后台渐进加载（低并发；未加载套件先用最近已加载套顶替） */
  if (ctx.bakeActive) startBakeBackground(ctx);

  api.ready = true;
  api.mounting = false;
  api.frame = ctx.frame;
  api.progress = (ctx.frame - FRAME0) / (FRAME1 - FRAME0);
  api.camera = ctx.camNode;
  api.root = ctx.root;
  api.animations = gltf.animations.map((c) => c.name);
  api._debug = {
    ctx,
    renderer,
    scene,
    camera,
    lights: ctx.lights,
    materials: ctx.materials,
    ao: ctx.ao,
    aoByMaterial: ctx.aoByMaterial,
    aoApplied: ctx.aoApplied,
    bake: ctx.bake,
    bakeMats: ctx.bakeMats,
    bakeBinds: ctx.bakeBinds,
    bakeFloor: ctx.bakeFloor,
    bakeApplied: ctx.bakeApplied,
    bakeActive: ctx.bakeActive,
    perf: ctx.perf,
    adaptive: ctx.adaptive,
    bakeStats: () => bakeStats(ctx),
    render: () => renderNow(ctx, ctx.frame),
    applyLook: (patch) => applyLook(ctx, patch),
  };
  ctx.perf.marks.ready = +(perfNow() - ctx.perf.t0).toFixed(1);

  if (typeof opts.onReady === 'function') opts.onReady(api);
  window.dispatchEvent(new CustomEvent('ampanim-ready', { detail: api }));
}

function bakeStats(ctx) {
  const bk = ctx.bake;
  return {
    mode: ctx.bakeActive ? 'bake' : 'pbr',
    dpr: ctx.dpr,
    baseDpr: resolveBaseDpr(ctx),
    adaptiveDrops: ctx.adaptive ? ctx.adaptive.drops.slice() : [],
    sets: bk && bk.sets ? bk.sets.map((s) => ({ name: s.name, status: s.status, textures: s.textures.size, floor: !!s.floorTex, failed: s.failed, level: s.level || 0 })) : [],
    bg: bk ? {
      total: bk._bgTotal, done: bk._bgDone, allLoaded: !!bk._bgAllLoaded,
      concurrency: bk._bgConcurrency || BAKE_BG_CONCURRENCY,
      tier: bk._bgTier || null, onDemand: !!bk._bgOnDemand,
      queued: bk._bgQueue ? bk._bgQueue.length : 0,
    } : null,
    /* LOD 层状态：active=至少一套在用 LOD 贴图；level 1=LOD / 2=全部套件已升 HD */
    lod: bk ? {
      enabled: !!bk._lodEnabled,
      active: !!bk._lodActive,
      level: bk._lodLevel || 0,
      setsLod: bk.sets ? bk.sets.filter((s) => s.level === 1).length : 0,
      setsHd: bk.sets ? bk.sets.filter((s) => s.level === 2).length : 0,
      upgraded: bk._lodUpgraded || 0,
      queue: bk._lodQueue ? bk._lodQueue.length : 0,
      done: bk._lodDone || 0,
      total: bk._lodTotal || 0,
      allLoaded: !!bk._lodAllLoaded,
      allHd: !!bk._lodAllHd,
    } : null,
    perf: ctx.perf ? Object.assign({}, ctx.perf.marks) : null,
  };
}

function resolveBaseDpr(ctx) {
  if (ctx.opts && ctx.opts.dpr != null) {
    const manual = Number(ctx.opts.dpr);
    if (isFinite(manual) && manual > 0) return clamp(manual, 1, DPR_CAP);
  }
  const raw = window.devicePixelRatio || 1;
  return clamp(Math.max(DPR_MIN, raw), 1, DPR_CAP);
}

/* 当前实际使用的 DPR：自适应降档后取 min(baseDpr, 降档值) */
function resolveDpr(ctx) {
  const base = resolveBaseDpr(ctx);
  const ad = ctx && ctx.adaptive;
  return (ad && ad.dpr != null) ? Math.min(base, ad.dpr) : base;
}

/* ------------------------------ 自适应 DPR ------------------------------ */
function adaptiveLadder(base) {
  const out = [clamp(base, 1, DPR_CAP)];
  for (const s of ADAPTIVE_STEPS) {
    if (s < base - 1e-3 && s >= 1) out.push(s);
  }
  out.sort((a, b) => b - a);
  return out;
}

/* 按帧预算降一档 DPR（只降不升）：重设缓冲区并立即重绘当前帧。
   正常机器（renderNow 同步耗时 < 48ms 且 rAF 出帧间隔正常）永远不会触发。 */
function dropAdaptiveDpr(ctx, cause) {
  const ad = ctx.adaptive;
  if (!ad || !ad.enabled || ctx.disposed) return false;
  const base = resolveBaseDpr(ctx);
  const ladder = adaptiveLadder(base);
  const cur = ad.dpr != null ? ad.dpr : base;
  let next = null;
  for (let i = 0; i < ladder.length; i++) {
    if (ladder[i] < cur - 1e-3) { next = ladder[i]; break; }
  }
  if (next == null) return false;
  ad.dpr = next;
  ad.slowStreak = 0;
  ad.paintStreak = 0;
  ad.drops.push({
    from: cur, to: next, cause: cause || 'sync',
    atMs: +(perfNow() - ctx.perf.t0).toFixed(0),
    frame: ctx.frame, frames: ad.frames,
  });
  ctx._adaptHold = true;      // 降档后的补绘不计入慢帧统计
  try {
    resize(ctx, true);        // resolveDpr → ad.dpr；同步 setPixelRatio / setSize / resizePost / renderNow
  } finally {
    ctx._adaptHold = false;
  }
  return true;
}

function noteRenderCost(ctx, ms) {
  const ad = ctx.adaptive;
  if (!ad) return;
  ad.lastSyncMs = +ms.toFixed(1);
  if (ctx._adaptHold || !ad.enabled || ctx.disposed) return;
  /* 先渲染 2 帧预热（首帧/换套后的首次绘制），不计入统计 */
  if (ad.frames < 2) { ad.frames++; return; }
  ad.frames++;
  if (ms > ADAPTIVE_SLOW_MS) {
    ad.slowStreak++;
    if (ad.slowStreak >= ADAPTIVE_SLOW_STREAK) {
      if (!dropAdaptiveDpr(ctx, 'sync')) ad.slowStreak = 0;
    }
  } else {
    ad.slowStreak = 0;
  }
  schedulePaintProbe(ctx);
}

/* 额外用 rAF 出帧间隔衡量 GPU 侧真实帧时间（同步提交很快但 GPU 很慢时也能识别） */
function schedulePaintProbe(ctx) {
  const ad = ctx.adaptive;
  if (!ad || !ad.enabled || ad.paintPending || ctx.disposed) return;
  if (typeof requestAnimationFrame !== 'function') return;
  ad.paintPending = true;
  const stamp = perfNow();
  ctx._paintRaf = requestAnimationFrame(() => {
    ad.paintPending = false;
    ctx._paintRaf = 0;
    if (ctx.disposed || !ctx.adaptive || !ad.enabled) return;
    const lat = perfNow() - stamp;
    if (lat > 1500) return;   // 标签页切后台/挂起后的陈旧回调，不计入
    ad.lastPaintMs = +lat.toFixed(1);
    if (ad.paintSamples < 2) { ad.paintSamples++; return; }
    ad.paintSamples++;
    if (lat > ADAPTIVE_PAINT_SLOW_MS) {
      ad.paintStreak++;
      if (ad.paintStreak >= ADAPTIVE_SLOW_STREAK) {
        if (!dropAdaptiveDpr(ctx, 'paint')) ad.paintStreak = 0;
      }
    } else if (lat < ADAPTIVE_PAINT_FAST_MS) {
      ad.paintStreak = 0;
    } else {
      ad.paintStreak = Math.max(0, ad.paintStreak - 1);
    }
  });
}

/* ==========================================================================
   模型处理：隐藏地面、识别相机、材质分级、挂 mixer
   ========================================================================== */
function setupModel(ctx, gltf) {
  const root = gltf.scene;
  ctx.root = root;

  const visited = new Set();
  root.traverse((o) => {
    if (o.isCamera && !ctx.camNode) ctx.camNode = o;
    if (!o.isMesh) return;

    const matName = (o.material && o.material.name) || '';
    const isGround = /^(平面|plane|ground)$/i.test((o.name || '').trim()) ||
                     /^(平面|plane|ground)$/i.test(matName.trim());
    if (isGround) {
      o.visible = false;
      o.castShadow = false;
      o.receiveShadow = false;
      o.frustumCulled = false;
      ctx.ground = o;
      return;
    }

    o.castShadow = true;
    o.receiveShadow = true;
    if (o.material && !visited.has(o.material)) {
      visited.add(o.material);
      gradeMaterial(ctx, o);
    }
    /* 材质：先按原逻辑调校（降级路径 / 无烘焙贴图材质用）；全光照烘焙启用时换成无光照烘焙材质 */
    if (ctx.bakeActive) {
      if (!applyBake(ctx, o)) applyAO(ctx, o);
    } else {
      /* AO 必须接在 gradeMaterial 之后：材质被重调/替换成 MeshPhysicalMaterial 后，再把 aoMap 挂到最终材质上 */
      applyAO(ctx, o);
    }
  });
  if (!ctx.camNode && gltf.cameras && gltf.cameras.length) ctx.camNode = gltf.cameras[0];
  if (!ctx.camNode) throw new Error('AmpAnim: GLB 中未找到相机');

  ctx.scene.add(root);

  /* 所有 clip 挂同一个 mixer，统一一条时间轴 */
  const mixer = new THREE.AnimationMixer(root);
  ctx.mixer = mixer;
  ctx.actions = [];
  ctx.maxDur = 0;
  for (const clip of gltf.animations) {
    ctx.maxDur = Math.max(ctx.maxDur, clip.duration);
    const action = mixer.clipAction(clip);
    action.setLoop(THREE.LoopOnce, 1);
    action.clampWhenFinished = true;
    action.enabled = true;
    action.play();
    ctx.actions.push(action);
  }
  if (!ctx.actions.length || !(ctx.maxDur > 0)) ctx.maxDur = FRAME1 / FPS;
}

/* ---------------- 材质调校 ----------------
   GLB 的 35 个材质是 Blender 导出的金属/clearcoat 材质：
   · Material_17/4/11/19：机身/旋钮 枪灰金属（带细颗粒粗糙度贴图）
   · Material_22..28：显示窗里的 7 枚金属按键
   · Material_15/16：背部亮银饰条；Material_20：面板上铬质指示条
   · Material_14/33：旋钮两侧的黄铜点缀
   · Material_21：显示窗黑玻璃（已有 KHR_materials_clearcoat）
   · Material_18/6/13/12/5：深色前脸/下裙/侧窗（升级为清漆材质）
   · Material_0..4/7..10/29..32：底脚哑光黑
   ------------------------------------------------------------------------- */
function gradeMaterial(ctx, mesh) {
  const src = mesh.material;
  if (!src) return;
  const name = (src.name || '').replace(/\.\d+$/, '');
  const maxAniso = Math.min(8, ctx.renderer.capabilities.getMaxAnisotropy());
  if (src.roughnessMap) src.roughnessMap.anisotropy = maxAniso;

  const wantsPhysical = /^Material_(18|6|13|12|5)$/.test(name);
  let mat = src;
  if (wantsPhysical && !src.isMeshPhysicalMaterial) {
    const p = new THREE.MeshPhysicalMaterial();
    THREE.MeshStandardMaterial.prototype.copy.call(p, src);
    p.name = src.name;
    mat = p;
    mesh.material = p;
  }

  mat.envMapIntensity = 1.2;

  /* 金属件去掉 Blender 那张 256px 的颗粒粗糙度贴图（在高光里会像铸铁/石材）；
     改成光滑缎面，让反射带干净、高级。 */
  const dropRoughMaps = () => {
    mat.roughnessMap = null;
    mat.metalnessMap = null;
  };

  switch (name) {
    /* 机身：深枪灰缎面金属 */
    case 'Material_17':
    case 'Material_4':
    case 'Material_11':
      dropRoughMaps();
      mat.color.setRGB(0.24, 0.255, 0.28);
      mat.metalness = 1;
      mat.roughness = 0.245;
      mat.envMapIntensity = 1.55;
      break;
    case 'Material_19': // 旋钮：更细腻一点，让高光带在圆柱面上流动
      dropRoughMaps();
      mat.color.setRGB(0.36, 0.38, 0.41);
      mat.metalness = 1;
      mat.roughness = 0.17;
      mat.envMapIntensity = 1.60;
      break;
    /* 显示窗内 7 枚按键：缎面镍，比机身亮两档 */
    case 'Material_22':
    case 'Material_23':
    case 'Material_24':
    case 'Material_25':
    case 'Material_26':
    case 'Material_27':
    case 'Material_28':
      dropRoughMaps();
      mat.color.setRGB(0.60, 0.62, 0.66);
      mat.metalness = 1;
      mat.roughness = 0.20;
      mat.envMapIntensity = 1.65;
      break;
    /* 背部亮银饰条：压住亮度防过曝 */
    case 'Material_15':
    case 'Material_16':
      dropRoughMaps();
      mat.color.setRGB(0.80, 0.82, 0.86);
      mat.metalness = 1;
      mat.roughness = 0.26;
      mat.envMapIntensity = 1.20;
      break;
    /* 黄铜/金色点缀 */
    case 'Material_14':
    case 'Material_33':
      mat.color.setRGB(0.95, 0.72, 0.32);
      mat.metalness = 1;
      mat.roughness = 0.18;
      mat.envMapIntensity = 1.5;
      break;
    /* 面板镀铬指示条 */
    case 'Material_20':
      mat.color.setRGB(0.86, 0.84, 0.80);
      mat.metalness = 1;
      mat.roughness = 0.035;
      mat.envMapIntensity = 1.8;
      break;
    /* 显示窗黑玻璃罩 */
    case 'Material_21':
      mat.color.setRGB(0.003, 0.004, 0.006);
      mat.metalness = 0;
      mat.roughness = 0.035;
      mat.clearcoat = 1;
      mat.clearcoatRoughness = 0.025;
      mat.envMapIntensity = 1.70;
      break;
    /* 前脸深色面板：缎黑清漆，暗部里也要有细节 */
    case 'Material_18':
      dropRoughMaps();
      mat.color.setRGB(0.018, 0.020, 0.025);
      mat.metalness = 0;
      mat.roughness = 0.34;
      mat.clearcoat = 0.42;
      mat.clearcoatRoughness = 0.20;
      mat.envMapIntensity = 1.20;
      break;
    /* 左右下裙深色块 */
    case 'Material_6':
    case 'Material_13':
      dropRoughMaps();
      mat.color.setRGB(0.014, 0.016, 0.021);
      mat.metalness = 0;
      mat.roughness = 0.32;
      mat.clearcoat = 0.32;
      mat.clearcoatRoughness = 0.22;
      mat.envMapIntensity = 1.15;
      break;
    /* 机身两侧的深色玻璃窗 */
    case 'Material_12':
    case 'Material_5':
      dropRoughMaps();
      mat.color.setRGB(0.008, 0.010, 0.014);
      mat.metalness = 0;
      mat.roughness = 0.05;
      mat.clearcoat = 1;
      mat.clearcoatRoughness = 0.035;
      mat.envMapIntensity = 1.55;
      break;
    default:
      /* 底脚等哑光黑件 */
      if (/^Material_(0|1|2|3|7|8|9|10|29|30|31|32)$/.test(name)) {
        mat.color.setRGB(0.024, 0.025, 0.028);
        mat.metalness = 0;
        mat.roughness = 0.58;
        mat.envMapIntensity = 0.7;
      }
      break;
  }

  ctx.materials.set(src.name || name, { src, mat, name });
}

function resolveAssetBase(url, opts, sub, optKey) {
  if (opts && typeof opts[optKey] === 'string' && opts[optKey]) return opts[optKey];
  const clean = String(url || DEFAULT_URL).replace(/[?#].*$/, '');
  const cut = clean.lastIndexOf('/');
  return (cut >= 0 ? clean.slice(0, cut + 1) : '') + sub + '/';
}

/* LOD GLB 路径：与主 GLB 同目录，xxx.glb → xxx_lod.glb（opts.lodModel 可覆盖） */
function lodModelUrl(url) {
  const s = String(url || DEFAULT_URL);
  if (/\.glb(\?|#|$)/i.test(s)) return s.replace(/\.glb(\?|#|$)/i, '_lod.glb$1');
  return s + '_lod.glb';
}

/* ==========================================================================
   Cycles 全光照 VDTM 烘焙接入（主路径）
   --------------------------------------------------------------------------
   · 资源：<glb 目录>/bake/bake_index.json + bake_uv.bin + <set>/bake_Material_XX.webp
     （opts.bake === false 关闭；opts.bakeBase 可覆盖目录）。
   · 贴图是 Cycles 渲染的 AgX sRGB 显示值，RGB 三通道；UV 布局为 AOBake（与 ao/ao_uv.bin 相同），
     运行时挂到 uv1，texture.channel = 1 + flipY = false 采样，原 TEXCOORD_0 不动。
   · 材质换成无光照 MeshBasicMaterial，通过 onBeforeCompile 混合最多 3 套贴图
     （uBakeW 逐帧 LUT 权重，覆盖灯光动画）；自建 RectArea/方向光只再用于接触阴影承接面，
     对无光照烘焙材质不起作用（等效关闭 PBR 灯组）。
   · 合成 pass 走直通模式（uToneMode = 1：线性曝光 → sRGB），不再叠加 ACES，避免二次色调映射。
   · 任一环节失败 → 自动退回上一版「AO + PBR 灯组」路径。
   ========================================================================== */
/* 配置一张烘焙贴图（AgX sRGB 显示值）。uvChannel：机身件用 1（uv1 / AOBake 布局），地面用 0（自带 uv）。
   anisotropy 在贴图首次上传 GPU 前写好：frame 1 俯角很小，顶面/前面板被压扁，默认 1x 会明显发糊。 */
function configureBakeTexture(tex, name, uvChannel, maxAniso) {
  tex.name = name;
  tex.flipY = false;                        // 侧车 UV 为 glTF 约定（v 向下）
  tex.channel = uvChannel;                  // 采样 uv1（机身）或 uv（地面）
  tex.colorSpace = THREE.SRGBColorSpace;    // AgX 显示值：硬件 sRGB 解码到线性（进合成前）
  tex.wrapS = THREE.ClampToEdgeWrapping;
  tex.wrapT = THREE.ClampToEdgeWrapping;
  tex.minFilter = THREE.LinearMipmapLinearFilter;  // 三线性 + mipmap，缩小/斜视时保持清晰
  tex.magFilter = THREE.LinearFilter;
  tex.generateMipmaps = true;
  tex.anisotropy = maxAniso || 1;
  tex.needsUpdate = true;
  return tex;
}

/* 逐帧 LUT：3 个采样槽的权重（与 applyPose 的插值公式一致）与原始套件槽位 */
function bakeWeightsAt(bake, frame) {
  const f = clamp(frame, FRAME0, FRAME1);
  const i0 = Math.floor(f);
  const i1 = Math.min(FRAME1, i0 + 1);
  const ft = f - i0;
  const a = i0 * 3; const b = i1 * 3;
  return [
    bake.lut[a] * (1 - ft) + bake.lut[b] * ft,
    bake.lut[a + 1] * (1 - ft) + bake.lut[b + 1] * ft,
    bake.lut[a + 2] * (1 - ft) + bake.lut[b + 2] * ft,
  ];
}

function bakeRawSlots(bake, frame) {
  const rf = clamp(Math.round(frame), 0, FRAME1) * 3;
  return [bake.slots[rf] | 0, bake.slots[rf + 1] | 0, bake.slots[rf + 2] | 0];
}

/* 某一帧真正用到的套件（权重 > 0 的槽）；用于首屏挑必需套件 + 后台优先级 */
function bakeRequiredSets(bake, frame) {
  const w = bakeWeightsAt(bake, frame);
  const s = bakeRawSlots(bake, frame);
  const out = [];
  for (let k = 0; k < 3; k++) {
    if (w[k] > 1e-3 && out.indexOf(s[k]) < 0) out.push(s[k]);
  }
  if (!out.length) out.push(s[0]);
  return out;
}

/* 可用套件（至少加载到一张贴图）；null 表示需重建缓存 */
function bakeRefreshAvail(bake) {
  const avail = [];
  const sets = bake.sets || [];
  for (let i = 0; i < sets.length; i++) {
    const t = sets[i].textures;
    if (t && t.size > 0) avail.push(i);
  }
  bake._avail = avail.length ? avail : [0];
  return bake._avail;
}

/* 目标套件未加载时，按套件中心帧距离找最近的已加载套件顶替（权重不变 → 等价归一到可用套） */
function bakeNearestAvailSlot(bake, si) {
  const avail = bake._avail || bakeRefreshAvail(bake);
  for (let i = 0; i < avail.length; i++) {
    if (avail[i] === si) return si;
  }
  const sets = bake.sets || [];
  const ts = sets[si];
  const tc = ts && isFinite(ts.center) ? ts.center : si * 16;
  let best = avail[0];
  let bestD = Infinity;
  for (let i = 0; i < avail.length; i++) {
    const ai = avail[i];
    const as = sets[ai];
    const ac = as && isFinite(as.center) ? as.center : ai * 16;
    const d = Math.abs(ac - tc);
    if (d < bestD - 1e-6 || (Math.abs(d - bestD) <= 1e-6 && Math.abs(ai - si) < Math.abs(best - si))) {
      bestD = d; best = ai;
    }
  }
  return best;
}

async function fetchBakeBundle(base) {
  const baseUrl = new URL(base, window.location.href);
  const manifest = await fetchWithRetry(new URL('bake_index.json', baseUrl).href, {
    as: 'json', label: 'bake_index.json', retries: LOAD_RETRY_MAX,
  });
  const uvBuf = await fetchWithRetry(new URL(manifest.uvBin || 'bake_uv.bin', baseUrl).href, {
    as: 'arrayBuffer', label: 'bake_uv.bin', retries: LOAD_RETRY_MAX,
  });
  return { manifest: manifest, uv: new Float32Array(uvBuf), baseUrl: baseUrl };
}

/* 单张烘焙贴图：网络/解码失败按 retries 退避重试（首屏 2 次，后台 1 次） */
async function loadBakeTexture(bake, url, retries) {
  let lastErr = null;
  for (let attempt = 0; attempt <= retries; attempt++) {
    if (attempt > 0) await retryWait(attempt);
    if (bake._disposed || (bake._ctx && bake._ctx.disposed)) return null;
    try {
      return await bake._loader.loadAsync(url);
    } catch (err) {
      lastErr = err;
    }
  }
  throw lastErr || new Error('bake texture failed');
}

/* 单张贴图加载 + 合并进对应套件（不抛错；失败只告警，套件内其余贴图照常）。
   job.lod === true → 写进该套的 LOD 层（lodTextures/lodFloorTex），否则写 HD 层（hdTextures/hdFloorTex）。 */
async function loadAndMergeBakeJob(bake, job, preUpload, retries) {
  const s = bake.sets[job.si];
  const isLod = !!job.lod;
  if (!s) return false;
  const attempted = isLod ? s.lodAttempted : s.attempted;
  if (!attempted || attempted.has(job.name)) return false;
  let tex = null;
  try {
    const raw = await loadBakeTexture(bake, job.url, retries != null ? retries : TEX_RETRY_BG);
    if (!raw) return false;
    if (bake._disposed || (bake._ctx && bake._ctx.disposed)) {
      if (raw && raw.dispose) raw.dispose();
      return false;
    }
    configureBakeTexture(raw, (isLod ? 'amp_bake_lod_' : 'amp_bake_') + s.name + '_' + job.name, job.kind === 'floor' ? 0 : 1, bake.maxAniso);
    tex = raw;
    /* 后台套件：贴图一到就预上传（含 mipmap 生成），把切换套件时的 GPU 上传卡顿摊到空闲时间 */
    if (preUpload && bake._renderer) {
      try { bake._renderer.initTexture(tex); } catch (_) { /* 预上传失败不影响正常渲染 */ }
    }
  } catch (err) {
    if (job.kind === 'floor') {
      console.warn('[AmpAnim] 地面烘焙贴图加载失败：' + s.name + ' ' + ((err && err.message) || err));
    } else {
      console.warn('[AmpAnim] bake 贴图加载失败：' + s.name + '/' + job.name + ' ' + ((err && err.message) || err));
    }
  }
  if (bake._disposed) { if (tex) tex.dispose(); return false; }
  attempted.add(job.name);
  if (isLod) s.lodLeft = Math.max(0, s.lodLeft - 1); else s.jobsLeft = Math.max(0, s.jobsLeft - 1);
  if (!tex) { if (isLod) s.lodFailed++; else s.failed++; return false; }
  if (job.kind === 'floor') {
    if (isLod) s.lodFloorTex = tex; else s.hdFloorTex = tex;
    if (bake.floor) bake.floor.texBySet[job.si] = tex;
  } else {
    if (isLod) s.lodTextures.set(job.name, tex); else s.hdTextures.set(job.name, tex);
  }
  return true;
}

/* 固定并发跑一批任务（首屏必需套件用） */
async function runBakeJobs(bake, jobs, concurrency, preUpload, retries) {
  let idx = 0;
  const n = Math.min(concurrency, jobs.length);
  const workers = [];
  for (let w = 0; w < n; w++) {
    workers.push((async () => {
      while (idx < jobs.length) {
        if (bake._disposed) return;
        const job = jobs[idx++];
        await loadAndMergeBakeJob(bake, job, preUpload, retries);
      }
    })());
  }
  await Promise.all(workers);
}

/* 首屏只加载 manifest/uv + 当前帧必需的套件（frame 1 → a 套，WebP 约 300KB / 35 张）；其余套件后台渐进
   LOD 层（bake_lod/，1/4 线性尺寸、约 26KB/套）：先上 LOD 首屏套件 → ready 更快，随后 HD 逐套无缝替换 */
async function loadBakeAssets(base, loadOpts) {
  loadOpts = loadOpts || {};
  const lodBase = loadOpts.lodBase || null;
  const wantLod = !!lodBase && loadOpts.lod !== false;
  let lodManifest = null;
  let bundle = null;
  if (wantLod) {
    const lodUrl = new URL('bake_lod_index.json', new URL(lodBase, window.location.href)).href;
    const lodP = fetchWithRetry(lodUrl, { as: 'json', label: 'bake_lod_index.json', retries: LOAD_RETRY_MAX })
      .catch((err) => { console.warn('[AmpAnim] LOD manifest 不可用，直接 HD 路径：' + ((err && err.message) || err)); return null; });
    const both = await Promise.all([fetchBakeBundle(base), lodP]);
    bundle = both[0];
    lodManifest = both[1];
  } else {
    bundle = await fetchBakeBundle(base);
  }
  const manifest = bundle.manifest;
  const uv = bundle.uv;
  const baseUrl = bundle.baseUrl;

  const materials = manifest.materials || {};
  const names = Object.keys(materials);
  const setDefs = Array.isArray(manifest.sets) ? manifest.sets : [];
  if (!names.length || !setDefs.length) throw new Error('bake manifest empty');

  const maxAniso = loadOpts.maxAniso || 1;
  const sets = setDefs.map((sd) => {
    const jobs = [];
    const sdName = sd.name;
    for (const name of names) {
      const rec = materials[name];
      let rel = rec && rec.tex;
      if (rel && typeof rel === 'object') rel = rel[sdName];
      if (!rel) continue;
      jobs.push({ name: name, kind: 'mat', url: new URL(rel, baseUrl).href });
    }
    if (manifest.floor && manifest.floor.tex) {
      const frel = manifest.floor.tex[sdName];
      if (frel) jobs.push({ name: 'Floor', kind: 'floor', url: new URL(frel, baseUrl).href });
    }
    return {
      name: sdName,
      frames: sd.frames || [],
      center: Number(sd.center),
      textures: new Map(),
      floorTex: null,
      status: 'pending',
      jobs: jobs,
      jobsLeft: jobs.length,
      failed: 0,
      attempted: new Set(),
      /* LOD / HD 两层：textures/floorTex 是「当前生效」层（随时可显示）；level 0 none / 1 lod / 2 hd */
      level: 0,
      hdTextures: null, hdFloorTex: null,
      lodJobs: null, lodTextures: null, lodFloorTex: null, lodAttempted: null, lodFailed: 0, lodLeft: 0,
    };
  });
  for (const s of sets) s.hdTextures = s.textures;

  /* LOD 层：同一份 slots/lut/uv 复用，贴图换成 bake_lod/ 的 1/4 线性尺寸版（bake_lod_index.json） */
  let lodUsable = !!(lodManifest && Array.isArray(lodManifest.sets) && lodManifest.sets.length === sets.length);
  if (lodUsable) {
    for (let i = 0; i < sets.length; i++) {
      const sd = lodManifest.sets[i];
      if (!sd || sd.name !== sets[i].name) { lodUsable = false; break; }
    }
  }
  if (lodUsable) {
    const lm = lodManifest.materials || {};
    const lnames = Object.keys(lm);
    const lodBaseUrl = new URL(lodBase, window.location.href);
    for (let i = 0; i < sets.length; i++) {
      const s = sets[i]; const sdName = s.name;
      const jobs = [];
      for (const name of lnames) {
        let rel = lm[name] && lm[name].tex;
        if (rel && typeof rel === 'object') rel = rel[sdName];
        if (!rel) continue;
        jobs.push({ name: name, kind: 'mat', url: new URL(rel, lodBaseUrl).href });
      }
      if (lodManifest.floor && lodManifest.floor.tex && lodManifest.floor.tex[sdName]) {
        jobs.push({ name: 'Floor', kind: 'floor', url: new URL(lodManifest.floor.tex[sdName], lodBaseUrl).href });
      }
      s.lodJobs = jobs;
      s.lodTextures = new Map();
      s.lodFloorTex = null;
      s.lodAttempted = new Set();
      s.lodFailed = 0;
      s.lodLeft = jobs.length;
    }
  }

  /* 逐帧：3 个采样槽对应的套件索引 slots[f] + 权重 lut[f]（frame 0..96） */
  const srcLut = Array.isArray(manifest.lut) ? manifest.lut : [];
  const srcSlots = Array.isArray(manifest.slots) ? manifest.slots : [];
  const nSets = sets.length;
  const lut = new Float32Array(97 * 3);
  const slots = new Int16Array(97 * 3);
  for (let f = 0; f < 97; f++) {
    const row = srcLut[f] || srcLut[Math.min(f, srcLut.length - 1)] || [1, 0, 0];
    lut[f * 3] = Number(row[0]) || 0;
    lut[f * 3 + 1] = Number(row[1]) || 0;
    lut[f * 3 + 2] = Number(row[2]) || 0;
    const srow = srcSlots[f] || srcSlots[Math.min(f, srcSlots.length - 1)] || [0, 0, 0];
    for (let k = 0; k < 3; k++) {
      const si = Number(srow[k]) || 0;
      slots[f * 3 + k] = clamp(si, 0, nSets - 1);
    }
  }

  /* 地面/背景：rect = [x0, x1, y0, y1]（Blender world x,y；glTF 世界 (x, 0, -y)）；贴图随套件陆续填入 */
  let floor = null;
  if (manifest.floor && manifest.floor.rect) {
    floor = {
      rect: manifest.floor.rect.slice(0, 4),
      alphaFade: manifest.floor.alphaFade != null ? manifest.floor.alphaFade : 0.16,
      texBySet: new Array(nSets).fill(null),
    };
  }

  const bake = {
    manifest: manifest, uv: uv, sets: sets, lut: lut, slots: slots,
    weights: { value: new THREE.Vector3(1, 0, 0) },
    floor: floor, base: baseUrl.href,
    maxAniso: maxAniso,
    _rev: 0,
    _avail: null,
    _slotKey: '',
    _resolvedKey: '',
    _disposed: false,
    _ctx: loadOpts.ctx || null,
    _renderer: loadOpts.renderer || null,
    _loader: new THREE.TextureLoader(),
    _bgStarted: false,
    _bgScheduled: false,
    _bgQueue: [],
    _bgTotal: 0,
    _bgDone: 0,
    _bgActive: 0,
    _bgLeftBySet: [],
    _bgFinishedSets: new Set(),
    _bgAllLoaded: false,
    _bgTier: null,
    _bgOnDemand: false,
    _bgConcurrency: BAKE_BG_CONCURRENCY,
    _netHandler: null,
    initialSets: [],
    /* LOD 层状态（bakeStats().lod） */
    lodManifest: lodManifest || null,
    _lodEnabled: !!lodUsable,
    _lodActive: false,
    _lodLevel: 0,
    _lodQueue: null,
    _lodActiveCount: 0,
    _lodTotal: 0,
    _lodDone: 0,
    _lodAllLoaded: false,
    _lodUpgraded: 0,
    _lodAllHd: false,
  };

  /* 首屏必需套件：与 GLB 并行加载，8 并发；加载完当前帧就能出图 */
  const initFrame = clamp(loadOpts.initialFrame != null ? loadOpts.initialFrame : FRAME0, FRAME0, FRAME1);
  const need = bakeRequiredSets(bake, initFrame);
  bake.initialSets = need.slice();

  /* 先上 LOD 首屏套件（1/4 线性尺寸，约 26KB/套）→ 几十毫秒~1 秒内就能 ready；HD 稍后由后台逐套补齐 */
  let lodInit = false;
  if (lodUsable) {
    const lodInitJobs = [];
    for (const si of need) {
      for (const job of sets[si].lodJobs) lodInitJobs.push({ si: si, name: job.name, kind: job.kind, url: job.url, lod: true });
    }
    await runBakeJobs(bake, lodInitJobs, BAKE_LOD_FIRST_CONCURRENCY, false, LOAD_RETRY_MAX);
    for (const si of need) {
      const s = sets[si];
      if (s.lodTextures.size > 0) {
        s.level = 1;
        s.textures = s.lodTextures;
        s.floorTex = s.lodFloorTex;
        s.status = 'ready';
        lodInit = true;
      }
    }
  }
  if (!lodInit) {
    /* 无 LOD（或 LOD 全失败）：原 HD 首屏路径 */
    const initJobs = [];
    for (const si of need) {
      for (const job of sets[si].jobs) initJobs.push({ si: si, name: job.name, kind: job.kind, url: job.url });
    }
    await runBakeJobs(bake, initJobs, BAKE_FIRST_CONCURRENCY, false, LOAD_RETRY_MAX);
    for (const si of need) {
      const s = sets[si];
      if (s.hdTextures.size > 0) { s.textures = s.hdTextures; s.floorTex = s.hdFloorTex; s.level = 2; }
      s.status = s.textures.size > 0 ? 'ready' : 'failed';
    }
  }
  let total = 0;
  for (const s of sets) total += s.textures.size;
  if (!total) throw new Error('bake textures none loaded');
  bake._avail = null;
  bakeRefreshAvail(bake);
  bake._lodEnabled = !!lodUsable;
  bake._lodActive = lodInit;
  bake._lodLevel = lodInit ? 1 : 0;
  return bake;
}

/* ---------------- 后台渐进加载：ready 后按网络分档补齐其余套件并合并 ----------------
   · 强网（默认 / 4g / 未知）：保持原策略 —— 4 并发后台补齐全部剩余套件
   · 中等（3g / downlink 1.5–5Mbps）：2 并发后台补齐
   · 弱网（2g / slow-2g / saveData / downlink < 1.5Mbps）：不主动跑后台，只按当前帧窗口
     （当前帧必需套件 + 下一套）1 并发预取；setFrame/scrub 进入新的帧区间时再预取下一套 */
function detectNetTier() {
  let c = null;
  try { c = navigator && navigator.connection; } catch (_) { c = null; }
  if (!c) return 'strong';
  if (c.saveData) return 'weak';
  if (c.effectiveType === 'slow-2g' || c.effectiveType === '2g') return 'weak';
  const dl = Number(c.downlink);
  const hasDl = isFinite(dl) && dl > 0;
  if (c.effectiveType === '3g') return hasDl && dl < 0.5 ? 'weak' : 'medium';
  if (c.effectiveType === '4g') {
    if (hasDl && dl < 0.5) return 'weak';
    if (hasDl && dl < 1.0) return 'medium';
    return 'strong';                      // 桌面默认估算值（headless 约 1.65）保持原策略
  }
  if (hasDl && dl < 1.0) return 'weak';
  if (hasDl && dl < 3.0) return 'medium';
  return 'strong';
}

function applyBakeNetPolicy(bake) {
  if (!bake) return;
  const tier = detectNetTier();
  bake._bgTier = tier;
  bake._bgOnDemand = tier === 'weak';
  bake._bgConcurrency = tier === 'strong' ? BAKE_BG_CONCURRENCY
    : (tier === 'medium' ? BAKE_BG_CONCURRENCY_MED : BAKE_BG_CONCURRENCY_WEAK);
}

/* 弱网按需窗口：当前帧必需套件 + 紧邻的下一套（沿动画前进方向提前预取一套） */
function bakeWeakWindow(bake, frame) {
  const need = bakeRequiredSets(bake, frame);
  const maxSet = bake.sets.length - 1;
  let last = 0;
  for (let i = 0; i < need.length; i++) { if (need[i] > last) last = need[i]; }
  const out = need.slice();
  const next = Math.min(maxSet, last + 1);
  if (out.indexOf(next) < 0) out.push(next);
  return out;
}

function startBakeBackground(ctx) {
  const bake = ctx.bake;
  if (!bake || bake._disposed || bake._bgStarted) return;
  bake._bgStarted = true;
  bake._ctx = ctx;
  bake._renderer = bake._renderer || ctx.renderer;
  applyBakeNetPolicy(bake);

  /* LOD 补量队列：首屏套件已是 LOD；其余套件先补 LOD（小图 ~26KB/套，不分网速档全速 6 并发）——
     页面启动门禁读 sets d/e 的 status，LOD 到位即变 ready（可以滚动），不用等 HD。d,e 排最前。 */
  if (bake._lodEnabled) {
    const urgent = [];
    const rest = [];
    for (let si = 0; si < bake.sets.length; si++) {
      const s = bake.sets[si];
      if (s.level >= 1 || !s.lodJobs) continue;
      for (const job of s.lodJobs) {
        if (s.lodAttempted.has(job.name)) continue;
        const j = { si: si, name: job.name, kind: job.kind, url: job.url, lod: true };
        if (BAKE_LOD_URGENT_SETS.indexOf(s.name) >= 0) urgent.push(j); else rest.push(j);
      }
    }
    bake._lodQueue = urgent.concat(rest);
    bake._lodTotal = bake._lodQueue.length;
    bake._lodDone = 0;
    bake._lodActiveCount = 0;
    bake._lodAllLoaded = bake._lodQueue.length === 0;
  }

  const queue = [];
  const leftBySet = [];
  for (let si = 0; si < bake.sets.length; si++) {
    const s = bake.sets[si];
    if (s.level >= 2 || s.status === 'failed') { leftBySet.push(0); continue; }
    let n = 0;
    for (const job of s.jobs) {
      if (!s.attempted.has(job.name)) {
        queue.push({ si: si, name: job.name, kind: job.kind, url: job.url });
        n++;
      }
    }
    leftBySet.push(n);
    if (n === 0 && s.level < 2) { s.status = s.textures.size > 0 ? 'ready' : 'failed'; }
  }
  bake._bgQueue = queue;
  bake._bgLeftBySet = leftBySet;
  bake._bgTotal = queue.length;
  bake._bgDone = 0;
  bake._bgActive = 0;
  bake._bgAllLoaded = queue.length === 0;
  /* 当前停在别的帧（ready 前页面已 setFrame）时，优先加载该帧需要的套件 */
  prioritizeBakeSetsForFrame(ctx, ctx.frame);
  /* 网络类型变化（如 WiFi→蜂窝）时重新分档并唤醒泵 */
  try {
    const navConn = navigator && navigator.connection;
    if (navConn && typeof navConn.addEventListener === 'function') {
      bake._netHandler = () => {
        if (bake._disposed || ctx.disposed) return;
        const prev = bake._bgTier + ':' + bake._bgConcurrency;
        applyBakeNetPolicy(bake);
        if (prev !== bake._bgTier + ':' + bake._bgConcurrency) scheduleBakePump(ctx, 80);
      };
      navConn.addEventListener('change', bake._netHandler);
    }
  } catch (_) { /* 无 connection 事件的环境忽略 */ }
  if (!bake._bgAllLoaded) scheduleBakePump(ctx, 160);
}

function scheduleBakePump(ctx, timeout) {
  const bake = ctx && ctx.bake;
  const lodPending = !!(bake && bake._lodQueue && (bake._lodQueue.length || bake._lodActiveCount));
  if (!bake || bake._disposed || ctx.disposed || (bake._bgAllLoaded && !lodPending) || bake._bgScheduled) return;
  bake._bgScheduled = true;
  const run = () => {
    bake._bgScheduled = false;
    if (!bake._disposed && !ctx.disposed) pumpBakeBg(ctx);
  };
  if (typeof requestIdleCallback === 'function') {
    requestIdleCallback(run, { timeout: timeout || 160 });
  } else {
    setTimeout(run, 0);
  }
}

function pumpBakeBg(ctx) {
  const bake = ctx.bake;
  if (!bake || bake._disposed || ctx.disposed) return;

  /* ---- 阶段 1：LOD 补量（小图全速，不分网速档；补齐前不启动 HD，避免抢带宽） ---- */
  if (bake._lodEnabled && bake._lodQueue && (bake._lodQueue.length || bake._lodActiveCount)) {
    while ((bake._lodActiveCount || 0) < BAKE_LOD_BG_CONCURRENCY && bake._lodQueue.length) {
      const job = bake._lodQueue.shift();
      const s = bake.sets[job.si];
      if (!s || s.level >= 1 || s.lodAttempted.has(job.name)) continue;
      bake._lodActiveCount = (bake._lodActiveCount || 0) + 1;
      loadAndMergeBakeJob(bake, job, true, TEX_RETRY_BG).then(() => {
        if (bake._disposed || ctx.disposed) return;
        bake._lodActiveCount = Math.max(0, (bake._lodActiveCount || 0) - 1);
        bake._lodDone = (bake._lodDone || 0) + 1;
        const s2 = bake.sets[job.si];
        if (s2 && s2.level < 1 && (s2.lodLeft || 0) <= 0) completeBakeLodSet(ctx, job.si);
        if (bake._lodDone >= bake._lodTotal) {
          bake._lodAllLoaded = true;
          ctx.perf.marks.bakeLodAllLoaded = +(perfNow() - ctx.perf.t0).toFixed(1);
          console.info('[AmpAnim] LOD 贴图补齐：' + bake.sets.length + ' 套 / ' + bake._lodTotal + ' 张，' + ctx.perf.marks.bakeLodAllLoaded + 'ms');
        }
        scheduleBakePump(ctx, 60);
      });
    }
    if (bake._lodQueue.length || bake._lodActiveCount) { scheduleBakePump(ctx, 60); return; }
  }

  /* ---- 阶段 2：HD 后台渐进加载（原逻辑：按网速档限并发 / 弱网按当前帧窗口 on-demand） ---- */
  if (!bake._bgQueue || bake._disposed || ctx.disposed || bake._bgAllLoaded) return;
  const limit = bake._bgConcurrency || BAKE_BG_CONCURRENCY;
  const windowSets = bake._bgOnDemand ? bakeWeakWindow(bake, ctx.frame) : null;
  while (bake._bgActive < limit && bake._bgQueue.length) {
    let job = null;
    if (windowSets) {
      let pick = -1;
      for (let i = 0; i < bake._bgQueue.length; i++) {
        if (windowSets.indexOf(bake._bgQueue[i].si) >= 0) { pick = i; break; }
      }
      if (pick < 0) break;          // 弱网：当前窗口已取完，等 setFrame 接近下一区间再取
      job = bake._bgQueue.splice(pick, 1)[0];
    } else {
      job = bake._bgQueue.shift();
    }
    const s = bake.sets[job.si];
    if (!s || s.level >= 2 || s.attempted.has(job.name)) continue;
    bake._bgActive++;
    loadAndMergeBakeJob(bake, job, true, TEX_RETRY_BG).then(() => {
      if (bake._disposed || ctx.disposed) return;
      bake._bgActive--;
      bake._bgDone++;
      const left = Math.max(0, (bake._bgLeftBySet[job.si] || 0) - 1);
      bake._bgLeftBySet[job.si] = left;
      if (left === 0 && !bake._bgFinishedSets.has(job.si)) {
        bake._bgFinishedSets.add(job.si);
        completeBakeSet(ctx, job.si);
      }
      if (bake._bgDone >= bake._bgTotal) {
        bake._bgAllLoaded = true;
        ctx.perf.marks.bakeAllLoaded = +(perfNow() - ctx.perf.t0).toFixed(1);
        console.info('[AmpAnim] 烘焙套件后台加载完成：' + bake.sets.length + ' 套 / ' + bake._bgTotal + ' 张，' + ctx.perf.marks.bakeAllLoaded + 'ms');
      }
      scheduleBakePump(ctx, 160);
    });
  }
}

/* LOD 套件全部贴图到位：status→ready（该套现在可显示，不管是 LOD 还是 HD）→ 刷新各材质套件贴图引用 → 需要则重绘 */
function completeBakeLodSet(ctx, si) {
  const bake = ctx.bake;
  if (!bake || bake._disposed) return;
  const s = bake.sets[si];
  if (!s || s.level >= 1) return;
  if (!(s.lodTextures && s.lodTextures.size > 0)) return;
  s.level = 1;
  s.textures = s.lodTextures;
  s.floorTex = s.lodFloorTex;
  if (s.status === 'pending') s.status = 'ready';
  bake._lodActive = true;
  if ((bake._lodLevel || 0) < 1) bake._lodLevel = 1;
  bake._avail = null;
  bakeRefreshAvail(bake);
  for (const bd of ctx.bakeBinds) {
    if (bd.isFloor) {
      if (s.floorTex) bd.texBySet[si] = s.floorTex;
    } else {
      const t = bd.matName ? s.textures.get(bd.matName) : null;
      if (t) bd.texBySet[si] = t;
    }
  }
  let force = false;
  if (!ctx.bakeFloor && bake.floor && bake.floor.texBySet.some(Boolean)) {
    setupBakeFloor(ctx);
    force = true;
  }
  bake._rev++;
  if (!ctx.ready) return;
  const raw = bakeRawSlots(bake, ctx.frame);
  const resolved = [
    bakeNearestAvailSlot(bake, raw[0]),
    bakeNearestAvailSlot(bake, raw[1]),
    bakeNearestAvailSlot(bake, raw[2]),
  ].join(',');
  if (force || resolved !== bake._resolvedKey) {
    bake._slotKey = '';
    renderNow(ctx, ctx.frame);
  }
}

/* 某个 HD 套件全部贴图到位：把该套从 LOD（或 pending）换成 HD 贴图 → 刷新绑定 → 当前帧用到则重绘。
   LOD→HD 的 resolved 槽位索引不变，所以要强制重新绑定（bake._slotKey = ''）+ 重绘。 */
function completeBakeSet(ctx, si) {
  const bake = ctx.bake;
  if (!bake || bake._disposed) return;
  const s = bake.sets[si];
  if (!s || s.level >= 2) return;
  if (!(s.hdTextures && s.hdTextures.size > 0)) {
    if (s.status === 'pending') s.status = 'failed';
    return;
  }
  const wasLod = s.level === 1;
  s.level = 2;
  s.textures = s.hdTextures;
  s.floorTex = s.hdFloorTex;
  if (s.status === 'pending') s.status = 'ready';
  if (bake.floor && s.floorTex) bake.floor.texBySet[si] = s.floorTex;
  if (wasLod) bake._lodUpgraded = (bake._lodUpgraded || 0) + 1;
  bake._avail = null;
  bakeRefreshAvail(bake);
  for (const bd of ctx.bakeBinds) {
    if (bd.isFloor) {
      if (s.floorTex) bd.texBySet[si] = s.floorTex;
    } else {
      const t = bd.matName ? s.textures.get(bd.matName) : null;
      if (t) bd.texBySet[si] = t;
    }
  }
  let force = false;
  if (!ctx.bakeFloor && bake.floor && bake.floor.texBySet.some(Boolean)) {
    setupBakeFloor(ctx);       // 首屏套件的地面贴图失败时，等别的套件地面贴图到位再建
    force = true;
  }
  bake._rev++;
  const allHd = bake.sets.every((x) => x.level === 2);
  if (allHd && bake._lodEnabled) { bake._lodLevel = 2; bake._lodAllHd = true; }
  if (!ctx.ready) return;
  const raw = bakeRawSlots(bake, ctx.frame);
  const resolved = [
    bakeNearestAvailSlot(bake, raw[0]),
    bakeNearestAvailSlot(bake, raw[1]),
    bakeNearestAvailSlot(bake, raw[2]),
  ].join(',');
  const usedHere = resolved.split(',').indexOf(String(si)) >= 0;
  if (force || usedHere || resolved !== bake._resolvedKey) {
    bake._slotKey = '';
    renderNow(ctx, ctx.frame);
  }
}

/* 页面 setFrame 撞到未加载的套件时，把该套件的待加载任务提到后台队列最前 */
function prioritizeBakeSetsForFrame(ctx, frame) {
  const bake = ctx && ctx.bake;
  if (!bake) return;
  const need = bakeRequiredSets(bake, frame);
  /* LOD 补量队列：同帧需要的套件（level 还 < 1）提到最前 */
  if (bake._lodQueue && bake._lodQueue.length) {
    const wl = [];
    for (const si of need) { const s = bake.sets[si]; if (s && s.level < 1) wl.push(si); }
    if (wl.length) {
      const lhead = []; const lrest = [];
      for (const job of bake._lodQueue) { if (wl.indexOf(job.si) >= 0) lhead.push(job); else lrest.push(job); }
      if (lhead.length !== bake._lodQueue.length) bake._lodQueue = lhead.concat(lrest);
      scheduleBakePump(ctx, 20);
    }
  }
  const q = bake._bgQueue;
  if (!q || !q.length) return;
  const wanted = [];
  for (const si of need) {
    const s = bake.sets[si];
    if (s && s.level < 2) wanted.push(si);
  }
  if (!wanted.length) return;
  const head = [];
  const rest = [];
  for (const job of q) {
    if (wanted.indexOf(job.si) >= 0) head.push(job); else rest.push(job);
  }
  if (head.length === q.length) {
    /* 顺序没变；弱网下若之前因窗口外暂停，也要唤醒泵把当前帧套件取回来 */
    if (bake._bgOnDemand && ctx.ready) scheduleBakePump(ctx, 20);
    return;
  }
  bake._bgQueue = head.concat(rest);
  if (bake._bgOnDemand && ctx.ready) scheduleBakePump(ctx, 20);
}

function disposeBakeAssets(bake) {
  if (!bake) return;
  bake._disposed = true;
  if (bake._bgQueue) bake._bgQueue.length = 0;
  try {
    if (bake._netHandler && navigator && navigator.connection && navigator.connection.removeEventListener) {
      navigator.connection.removeEventListener('change', bake._netHandler);
    }
  } catch (_) { /* ignore */ }
  bake._netHandler = null;
  const seen = new Set();
  const kill = (t) => { if (t && !seen.has(t)) { seen.add(t); t.dispose(); } };
  if (bake.sets) {
    for (const s of bake.sets) {
      if (s.textures) {
        for (const t of s.textures.values()) kill(t);
        s.textures.clear();
      }
      if (s.floorTex) { kill(s.floorTex); s.floorTex = null; }
      if (s.hdTextures) { for (const t of s.hdTextures.values()) kill(t); s.hdTextures.clear(); }
      if (s.lodTextures) { for (const t of s.lodTextures.values()) kill(t); s.lodTextures.clear(); }
      if (s.lodFloorTex) { kill(s.lodFloorTex); s.lodFloorTex = null; }
      if (s.hdFloorTex) { kill(s.hdFloorTex); s.hdFloorTex = null; }
    }
  }
  if (bake._lodQueue) bake._lodQueue.length = 0;
  if (bake.floor) {
    if (bake.floor.texBySet) for (const t of bake.floor.texBySet) { if (t) kill(t); }
    bake.floor = null;
  }
}

/* 创建「三槽混合」无光照烘焙材质：map=槽0，uBakeT1/uBakeT2=槽1/2，uBakeW=共享逐帧权重。
   贴图为 AgX sRGB（硬件解码到线性）；所有机身材质与地面共用同一个权重对象。
   opts.floorFade > 0 时用于地面：transparent + 深度不写 + 四边 alpha 渐隐，叠在页面深色底上。 */
function createBakeMixMaterial(ctx, name, texBySet, opts) {
  opts = opts || {};
  const bake = ctx.bake;
  const n = texBySet.length;
  const base = texBySet.find(Boolean) || texBySet[0];
  const uBakeT1 = { value: (n > 1 && texBySet[1]) || base };
  const uBakeT2 = { value: (n > 2 && texBySet[2]) || base };
  const uBakeW = bake.weights;
  const floorFade = opts.floorFade || 0;
  const isFloor = floorFade > 0;
  const mat = new THREE.MeshBasicMaterial({
    map: base,
    color: 0xffffff,
    transparent: isFloor,
    depthWrite: !isFloor,
    depthTest: true,
    toneMapped: false,
    fog: false,
  });
  mat.name = (isFloor ? 'baked_floor' : 'baked_') + name;
  mat.userData = { ampBake: { uBakeT1, uBakeT2, uBakeW, texBySet, base, orig: opts.orig || null } };
  const fadeCode = isFloor
    ? '  float ampBakeEdge = min( min( vMapUv.x, 1.0 - vMapUv.x ), min( vMapUv.y, 1.0 - vMapUv.y ) );\n' +
      '  diffuseColor.a *= smoothstep( 0.0, ' + floorFade.toFixed(4) + ', ampBakeEdge );\n'
    : '';
  mat.onBeforeCompile = (shader) => {
    shader.uniforms.uBakeT1 = uBakeT1;
    shader.uniforms.uBakeT2 = uBakeT2;
    shader.uniforms.uBakeW = uBakeW;
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', '#include <common>\nuniform sampler2D uBakeT1;\nuniform sampler2D uBakeT2;\nuniform vec3 uBakeW;')
      .replace('#include <map_fragment>', `
#ifdef USE_MAP
  vec4 ampBakeSample = texture2D( map, vMapUv );
  vec3 ampBakeColor = ampBakeSample.rgb * uBakeW.x
                    + texture2D( uBakeT1, vMapUv ).rgb * uBakeW.y
                    + texture2D( uBakeT2, vMapUv ).rgb * uBakeW.z;
  diffuseColor.rgb *= ampBakeColor;
${fadeCode}#endif
`);
  };
  mat.customProgramCacheKey = () => (isFloor ? 'amp-baked-floor-v1' : 'amp-baked-v1');
  /* bind 里带上 matName / isFloor：后台套件到达时按套件索引回填 texBySet[i] */
  return { mat, bind: { mat, texBySet, uBakeT1, uBakeT2, base, matName: opts.matName || name, isFloor } };
}

function applyBake(ctx, mesh) {
  const bake = ctx.bake;
  if (!bake || !mesh || !mesh.geometry) return false;
  const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
  if (mats.length !== 1 || !mats[0]) return false;
  const orig = mats[0];
  const name = (orig.name || '').replace(/\.\d+$/, '');
  const rec = bake.manifest.materials && bake.manifest.materials[name];
  const texBySet = bake.sets.map((s) => (s.textures ? s.textures.get(name) : null) || null);
  const first = texBySet.find(Boolean);
  if (!rec || !first) return false;
  for (let i = 0; i < texBySet.length; i++) if (!texBySet[i]) texBySet[i] = first;

  const start = rec.uvOffset | 0;
  const count = rec.count | 0;
  if (start < 0 || count <= 0 || start + count * 2 > bake.uv.length) return false;
  const geo = prepareAoGeometry(mesh.geometry, bake.uv.subarray(start, start + count * 2), count);
  if (!geo) return false;
  mesh.geometry = geo;

  /* 各向异性在 configureBakeTexture 里已写好；这里只兜底尚未覆盖到的贴图（首屏套件首次上传前） */
  const maxAniso = bake.maxAniso || Math.min(8, ctx.renderer.capabilities.getMaxAnisotropy());
  for (const t of texBySet) if (t.anisotropy !== maxAniso) t.anisotropy = maxAniso;

  const built = createBakeMixMaterial(ctx, name, texBySet, { orig, matName: name });
  mesh.material = built.mat;
  ctx.bakeMats.push(built.mat);
  ctx.bakeBinds.push(built.bind);
  ctx.bakeApplied++;
  return true;
}

/* 地面/背景：把 manifest.floor 的矩形（Blender world x0..x1, y0..y1 → glTF (x, 0, -y)）做成 3D 地面 quad，
   贴 Cycles 烘焙的地面贴图（含机身柔影、4 盏面光的灯池/反光），四边 alpha 渐隐叠到页面深色底上。 */
function setupBakeFloor(ctx) {
  if (ctx.bakeFloor) return;
  const bake = ctx.bake;
  const f = bake && bake.floor;
  if (!f || !f.texBySet || !f.texBySet.length) return;
  const first = f.texBySet.find(Boolean);
  if (!first) return;      // 地面贴图都还没到（首屏套件的地面贴图失败时，等后台套件到达后由 completeBakeSet 再建）
  const x0 = f.rect[0], x1 = f.rect[1], y0 = f.rect[2], y1 = f.rect[3];
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array([
    x0, 0, -y0,   x1, 0, -y0,   x1, 0, -y1,   x0, 0, -y1,
  ]), 3));
  geo.setAttribute('uv', new THREE.BufferAttribute(new Float32Array([
    0, 1,   1, 1,   1, 0,   0, 0,
  ]), 2));
  geo.setIndex([0, 1, 2, 0, 2, 3]);
  geo.computeBoundingSphere();
  const texBySet = f.texBySet.slice();
  for (let i = 0; i < texBySet.length; i++) if (!texBySet[i]) texBySet[i] = first;
  const maxAniso = bake.maxAniso || Math.min(8, ctx.renderer.capabilities.getMaxAnisotropy());
  for (const t of texBySet) if (t.anisotropy !== maxAniso) t.anisotropy = maxAniso;
  const built = createBakeMixMaterial(ctx, 'Floor', texBySet, { floorFade: f.alphaFade, matName: 'Floor' });
  const mesh = new THREE.Mesh(geo, built.mat);
  mesh.name = 'bakeFloor';
  mesh.frustumCulled = false;
  mesh.matrixAutoUpdate = false;
  ctx.scene.add(mesh);
  ctx.bakeFloor = mesh;
  ctx.bakeMats.push(built.mat);
  ctx.bakeBinds.push(built.bind);
}

/* ==========================================================================
   Cycles 烘焙 AO 接入（降级路径）
   --------------------------------------------------------------------------
   · 资源：<glb 目录>/ao/ao_index.json + ao_uv.bin + ao_Material_XX.webp（可选 opts.aoBase 覆盖，
     opts.ao === false 关闭）。
   · 原 GLB 的 TEXCOORD_0 是重叠投影 UV，不能直接烘 AO；Blender 端对每个 mesh 焊接顶点后
     Smart UV Project 出一套 AO 专用 UV，按 GLB 顶点顺序写进 ao_uv.bin（glTF 约定，v 向下）。
     运行时把它挂成第二个 UV 属性 uv1，aoMap.channel = 1 + texture.flipY = false 采样，
     原 uv / 其他贴图不受影响。GLB 三角形是 index 0..N-1 的顶点汤，uv1 直接按顶点写入。
   · 材质：aoMapIntensity 走 three 原生 aoMap（遮蔽 IBL 漫反射、清漆间接高光与 IBL 高光）；
     额外通过 onBeforeCompile 在 aomap_fragment 之后按权重把 AO 乘进直接光漫反射/高光
     （RectAreaLight、方向光），权重见 LOOK.aoDirectDiffuse / LOOK.aoDirectSpecular。
   ========================================================================== */
async function loadAoAssets(base) {
  const baseUrl = new URL(base, window.location.href);
  const manifest = await fetchWithRetry(new URL('ao_index.json', baseUrl).href, {
    as: 'json', label: 'ao_index.json', retries: LOAD_RETRY_MAX,
  });
  const uvBuf = await fetchWithRetry(new URL(manifest.uvBin || 'ao_uv.bin', baseUrl).href, {
    as: 'arrayBuffer', label: 'ao_uv.bin', retries: LOAD_RETRY_MAX,
  });
  const uv = new Float32Array(uvBuf);

  const materials = manifest.materials || {};
  const names = Object.keys(materials);
  const loader = new THREE.TextureLoader();
  const textures = new Map();
  const loaded = await Promise.all(names.map(async (name) => {
    const rec = materials[name];
    if (!rec || !rec.tex) return null;
    try {
      const tex = await loadWithRetry(loader, new URL(rec.tex, baseUrl).href, 'ao ' + name, 1);
      tex.name = 'amp_ao_' + name;
      tex.flipY = false;                     // 侧车 UV 为 glTF 约定（v 向下），与 TEXCOORD_0 一致
      tex.channel = 1;                       // 采样 uv1
      tex.colorSpace = THREE.NoColorSpace;   // 线性遮蔽数据，不做 sRGB 解码
      tex.wrapS = THREE.ClampToEdgeWrapping;
      tex.wrapT = THREE.ClampToEdgeWrapping;
      tex.minFilter = THREE.LinearMipmapLinearFilter;
      tex.magFilter = THREE.LinearFilter;
      tex.needsUpdate = true;
      return [name, tex];
    } catch (err) {
      console.warn('[AmpAnim] AO 贴图加载失败：' + name + ' ' + ((err && err.message) || err));
      return null;
    }
  }));
  for (const item of loaded) if (item) textures.set(item[0], item[1]);
  return { manifest, uv, textures, base: baseUrl.href };
}

function disposeAoAssets(ao) {
  if (!ao) return;
  if (ao.textures) {
    for (const t of ao.textures.values()) t.dispose();
    ao.textures.clear();
  }
}

const AO_DIRECT_PARS = `
#ifdef USE_AOMAP
uniform float ampAoDirectDiffuse;
uniform float ampAoDirectSpecular;
#endif
`;

const AO_DIRECT_APPLY = `
#ifdef USE_AOMAP
  {
    float ampAo = clamp( ambientOcclusion, 0.0, 1.0 );
    reflectedLight.directDiffuse *= mix( 1.0, ampAo, ampAoDirectDiffuse );
    reflectedLight.directSpecular *= mix( 1.0, ampAo, ampAoDirectSpecular );
  }
#endif
`;

function attachAoDirectHook(mat) {
  if (!mat.userData) mat.userData = {};
  if (mat.userData.ampAoHook) return;
  mat.userData.ampAoHook = true;
  mat.onBeforeCompile = (shader) => {
    shader.uniforms.ampAoDirectDiffuse = { value: LOOK.aoDirectDiffuse };
    shader.uniforms.ampAoDirectSpecular = { value: LOOK.aoDirectSpecular };
    mat.userData.ampAoUniforms = shader.uniforms;
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <aomap_pars_fragment>', '#include <aomap_pars_fragment>\n' + AO_DIRECT_PARS)
      .replace('#include <aomap_fragment>', '#include <aomap_fragment>\n' + AO_DIRECT_APPLY);
  };
  mat.customProgramCacheKey = () => 'amp-ao-direct-v1';
}

function prepareAoGeometry(geo, uvSlice, count) {
  const pos = geo.getAttribute('position');
  if (!pos) return null;
  const index = geo.getIndex();

  /* 快路径：GLB 为顶点汤（index = 0..N-1），uvSlice 直接按顶点顺序挂成 uv1 */
  if (pos.count === count && (!index || index.count === count)) {
    let sequential = true;
    if (index) {
      for (let i = 0; i < count; i++) {
        if (index.getX(i) !== i) { sequential = false; break; }
      }
    }
    if (sequential) {
      geo.setAttribute('uv1', new THREE.BufferAttribute(uvSlice, 2));
      return geo;
    }
  }

  /* 通用回退：顶点顺序与侧车不同 → 拆成非索引几何，逐角写 uv1（uvSlice 仍按原顶点索引取） */
  const nAttr = geo.getAttribute('normal');
  const uvAttr = geo.getAttribute('uv');
  const n = index ? index.count : pos.count;
  const p = new Float32Array(n * 3);
  const nn = nAttr ? new Float32Array(n * 3) : null;
  const u0 = uvAttr ? new Float32Array(n * 2) : null;
  const u1 = new Float32Array(n * 2);
  for (let k = 0; k < n; k++) {
    const v = index ? index.getX(k) : k;
    p[k * 3] = pos.getX(v); p[k * 3 + 1] = pos.getY(v); p[k * 3 + 2] = pos.getZ(v);
    if (nn) { nn[k * 3] = nAttr.getX(v); nn[k * 3 + 1] = nAttr.getY(v); nn[k * 3 + 2] = nAttr.getZ(v); }
    if (u0) { u0[k * 2] = uvAttr.getX(v); u0[k * 2 + 1] = uvAttr.getY(v); }
    if (v * 2 + 1 < uvSlice.length) { u1[k * 2] = uvSlice[v * 2]; u1[k * 2 + 1] = uvSlice[v * 2 + 1]; }
  }
  const g = new THREE.BufferGeometry();
  g.name = geo.name || '';
  g.setAttribute('position', new THREE.BufferAttribute(p, 3));
  if (nn) g.setAttribute('normal', new THREE.BufferAttribute(nn, 3));
  if (u0) g.setAttribute('uv', new THREE.BufferAttribute(u0, 2));
  g.setAttribute('uv1', new THREE.BufferAttribute(u1, 2));
  g.computeBoundingBox();
  g.computeBoundingSphere();
  return g;
}

function applyAO(ctx, mesh) {
  const ao = ctx.ao;
  if (!ao || !mesh || !mesh.geometry) return;
  const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
  if (mats.length !== 1 || !mats[0]) return;   // 本 GLB 每个 mesh 单材质，按 material.name 一一对应
  const mat = mats[0];
  const name = (mat.name || '').replace(/\.\d+$/, '');
  const rec = ao.manifest.materials && ao.manifest.materials[name];
  const tex = ao.textures.get(name);
  if (!rec || !tex) return;
  const start = rec.uvOffset | 0;
  const count = rec.count | 0;
  if (start < 0 || count <= 0 || start + count * 2 > ao.uv.length) return;

  const geo = prepareAoGeometry(mesh.geometry, ao.uv.subarray(start, start + count * 2), count);
  if (!geo) return;
  mesh.geometry = geo;

  tex.anisotropy = Math.min(8, ctx.renderer.capabilities.getMaxAnisotropy());
  mat.aoMap = tex;
  mat.aoMapIntensity = LOOK.aoIntensity;
  attachAoDirectHook(mat);
  mat.needsUpdate = true;

  ctx.aoByMaterial.set(name, mat);
  ctx.aoApplied = (ctx.aoApplied || 0) + 1;
}

/* ==========================================================================
   灯光：矩形柔光箱（LTC 高光）+ 方向光（实体投影）
   ========================================================================== */
function setupLights(ctx) {
  if (!rectLibReady) {
    RectAreaLightUniformsLib.init();
    rectLibReady = true;
  }
  const scene = ctx.scene;
  const target = new THREE.Vector3();

  for (const [name, cfg] of Object.entries(LIGHT_RIG)) {
    const l = new THREE.RectAreaLight(cfg.color, cfg.intensity, cfg.w, cfg.h);
    l.position.set(cfg.pos[0], cfg.pos[1], cfg.pos[2]);
    target.set(cfg.target[0], cfg.target[1], cfg.target[2]);
    l.lookAt(target);
    l.name = name;
    l.userData = { kind: 'rect', cfg };
    scene.add(l);
    ctx.lights[name] = l;
  }

  const key = new THREE.DirectionalLight(DIR_LIGHTS.key.color, DIR_LIGHTS.key.intensity);
  key.position.set(...DIR_LIGHTS.key.pos);
  key.target.position.set(0.15, 0.08, 0.05);
  key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048);
  key.shadow.camera.left = -2.1;
  key.shadow.camera.right = 2.1;
  key.shadow.camera.top = 2.1;
  key.shadow.camera.bottom = -2.1;
  key.shadow.camera.near = 0.5;
  key.shadow.camera.far = 12;
  key.shadow.bias = -0.0003;
  key.shadow.normalBias = 0.018;
  key.shadow.radius = 4;
  key.name = 'dirKey';
  key.userData = { kind: 'dir', cfg: DIR_LIGHTS.key };
  scene.add(key, key.target);
  ctx.lights.key = key;

  const fill = new THREE.DirectionalLight(DIR_LIGHTS.fill.color, DIR_LIGHTS.fill.intensity);
  fill.position.set(...DIR_LIGHTS.fill.pos);
  fill.target.position.set(0, 0.14, 0);
  fill.name = 'dirFill';
  fill.userData = { kind: 'dir', cfg: DIR_LIGHTS.fill };
  scene.add(fill, fill.target);
  ctx.lights.fill = fill;
}

/* ==========================================================================
   接地：原 GLB 的 10x10 地面隐藏，改用自己的接触阴影 + 柔边投影承接面
   ========================================================================== */
function setupGround(ctx) {
  const scene = ctx.scene;

  /* 全光照烘焙模式：地面灯池 / 机身柔影已经烘进地面贴图（setupBakeFloor），不再叠加程序化接触阴影 */
  if (ctx.bakeActive) {
    ctx.contactShadow = null;
    ctx.shadowCatcher = null;
    return;
  }

  /* 1) 径向椭圆接触阴影（程序化 alphaMap，中心深、边缘完全透明） */
  const S = 512;
  const cv = document.createElement('canvas');
  cv.width = S; cv.height = S;
  const g = cv.getContext('2d');
  g.fillStyle = '#000';
  g.fillRect(0, 0, S, S);
  g.save();
  g.translate(S / 2, S / 2);
  g.scale(1.0, 0.58);
  const grad = g.createRadialGradient(0, 0, 0, 0, 0, S * 0.49);
  grad.addColorStop(0.00, '#ffffff');
  grad.addColorStop(0.34, '#d8d8d8');
  grad.addColorStop(0.62, '#7a7a7a');
  grad.addColorStop(0.84, '#252525');
  grad.addColorStop(1.00, '#000000');
  g.fillStyle = grad;
  g.beginPath();
  g.arc(0, 0, S * 0.49, 0, Math.PI * 2);
  g.fill();
  g.restore();

  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.NoColorSpace;
  tex.needsUpdate = true;

  const blobMat = new THREE.MeshBasicMaterial({
    color: 0x000000,
    transparent: true,
    opacity: 0.66,
    alphaMap: tex,
    depthWrite: false,
    toneMapped: false,
  });
  const blob = new THREE.Mesh(new THREE.PlaneGeometry(3.55, 1.62), blobMat);
  blob.rotation.x = -Math.PI / 2;
  blob.position.set(0.0, 0.0022, 0.03);
  blob.renderOrder = -10;
  blob.name = 'contactShadow';
  scene.add(blob);
  ctx.contactShadow = blob;

  /* 2) 实体投影承接面：ShadowMaterial 输出半透明黑，保留 canvas alpha */
  const catcherMat = new THREE.ShadowMaterial({ color: 0x000000, opacity: 0.42, transparent: true });
  const catcher = new THREE.Mesh(new THREE.PlaneGeometry(9, 7), catcherMat);
  catcher.rotation.x = -Math.PI / 2;
  catcher.position.set(0, 0.001, 0);
  catcher.receiveShadow = true;
  catcher.renderOrder = -9;
  catcher.name = 'shadowCatcher';
  scene.add(catcher);
  ctx.shadowCatcher = catcher;
}

/* ==========================================================================
   轻量后期管线（不依赖 EffectComposer，完整保留 alpha）
   --------------------------------------------------------------------------
   scene → HalfFloat MSAA 离屏（线性 HDR）
        → 高光阈值提取（1/2 分辨率）→ 高斯 H/V 模糊 → 宽半径 H/V 模糊（1/4）
        → 合成到屏幕：scene + bloom、ACES Filmic、sRGB、轻微 S 曲线、饱和度
   alpha 直接沿用 scene 的 alpha：透明背景、接触阴影、ShadowMaterial 都不受影响。
   ========================================================================== */
const FS_VERT = `
precision highp float;
uniform mat4 modelViewMatrix;
uniform mat4 projectionMatrix;
attribute vec3 position;
attribute vec2 uv;
varying vec2 vUv;
void main() {
  vUv = uv;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}`;

const BRIGHT_FRAG = `
precision highp float;
uniform sampler2D tScene;
uniform float uThreshold;
uniform float uKnee;
uniform float uMaxBright;
varying vec2 vUv;
void main() {
  vec3 c = texture2D(tScene, vUv).rgb;
  float br = max(c.r, max(c.g, c.b));
  float w = smoothstep(uThreshold, uThreshold + uKnee, br);
  vec3 b = min(c * w, vec3(uMaxBright));
  gl_FragColor = vec4(b, 1.0);
}`;

const COPY_FRAG = `
precision highp float;
uniform sampler2D tInput;
varying vec2 vUv;
void main() {
  gl_FragColor = vec4(texture2D(tInput, vUv).rgb, 1.0);
}`;

const BLUR_FRAG = `
precision highp float;
uniform sampler2D tInput;
uniform vec2 uStep;
varying vec2 vUv;
void main() {
  /* 5-tap 线性采样高斯（sigma≈1.75 texel） */
  vec3 sum = texture2D(tInput, vUv).rgb * 0.2270270270;
  vec2 o1 = uStep * 1.3846153846;
  vec2 o2 = uStep * 3.2307692308;
  sum += texture2D(tInput, vUv + o1).rgb * 0.3162162162;
  sum += texture2D(tInput, vUv - o1).rgb * 0.3162162162;
  sum += texture2D(tInput, vUv + o2).rgb * 0.0702702703;
  sum += texture2D(tInput, vUv - o2).rgb * 0.0702702703;
  gl_FragColor = vec4(sum, 1.0);
}`;

const COMPOSITE_FRAG = `
precision highp float;
uniform sampler2D tScene;
uniform sampler2D tNarrow;
uniform sampler2D tWide;
uniform float uExposure;
uniform float uBloomStrength;
uniform float uBloomNarrow;
uniform float uBloomWide;
uniform float uCurve;
uniform float uSaturation;
uniform float uToneMode;     // 0 = ACES（PBR 路径） 1 = 直通（烘焙贴图已是 AgX 显示值）
varying vec2 vUv;

vec3 RRTAndODTFit(vec3 v) {
  vec3 a = v * (v + 0.0245786) - 0.000090537;
  vec3 b = v * (0.983729 * v + 0.4329510) + 0.238081;
  return a / b;
}

vec3 acesFilmic(vec3 color) {
  const mat3 ACESInputMat = mat3(
    vec3(0.59719, 0.07600, 0.02840),
    vec3(0.35458, 0.90834, 0.13383),
    vec3(0.04823, 0.01566, 0.83777)
  );
  const mat3 ACESOutputMat = mat3(
    vec3( 1.60475, -0.10208, -0.00327),
    vec3(-0.53108,  1.10813, -0.07276),
    vec3(-0.07367, -0.00605,  1.07602)
  );
  color *= uExposure / 0.6;
  color = ACESInputMat * color;
  color = RRTAndODTFit(color);
  color = ACESOutputMat * color;
  return clamp(color, 0.0, 1.0);
}

vec3 srgbOETF(vec3 c) {
  vec3 lo = c * 12.92;
  vec3 hi = 1.055 * pow(max(c, vec3(0.0)), vec3(1.0 / 2.4)) - 0.055;
  return mix(hi, lo, vec3(lessThanEqual(c, vec3(0.0031308))));
}

void main() {
  vec4 sc = texture2D(tScene, vUv);
  vec3 bloom = (texture2D(tNarrow, vUv).rgb * uBloomNarrow + texture2D(tWide, vUv).rgb * uBloomWide) * uBloomStrength;
  /* 泛光只叠加在模型覆盖的像素上：alpha 不变，透明背景不会被 bloom 污染 */
  vec3 col = sc.rgb + bloom * sc.a;
  if ( uToneMode > 0.5 ) {
    /* 烘焙直通：sceneRT 里是 sRGB 解码后的线性值（贴图已是 AgX 显示结果；半透明地面像素是预乘色），
       先还原直通色，再只乘曝光并编码回 sRGB，不再做 ACES，避免二次色调映射。 */
    vec3 straight = sc.rgb / max( sc.a, 0.0001 );
    col = clamp( straight * uExposure, 0.0, 1.0 );
    col = srgbOETF( col );
  } else {
    col = acesFilmic( col );
    col = srgbOETF( clamp( col, 0.0, 1.0 ) );
  }
  /* 轻微 S 曲线：暗部/亮部两端不动，只压一点中间调，提升金属的“硬”质感 */
  vec3 c = clamp(col, 0.0, 1.0);
  c = c + uCurve * c * (1.0 - c) * (c - 0.5) * 4.0;
  c = clamp(c, 0.0, 1.0);
  float luma = dot(c, vec3(0.2126, 0.7152, 0.0722));
  c = clamp(mix(vec3(luma), c, uSaturation), 0.0, 1.0);
  gl_FragColor = vec4(c, sc.a);
}`;

const POST_PARAMS = {
  threshold: LOOK.bloomThreshold,
  knee: LOOK.bloomKnee,
  strength: LOOK.bloomStrength,
  narrow: LOOK.bloomNarrow,
  wide: LOOK.bloomWide,
  curve: LOOK.curve,
  saturation: LOOK.saturation,
  maxBright: 12.0,
};

/* 烘焙直通模式的后期参数：贴图是 AgX 显示值（线性域 0..1，一般 <0.6），阈值/强度都更低，只做轻微高光泛光 */
const BAKED_POST_PARAMS = {
  threshold: LOOK.bakeBloomThreshold,
  knee: LOOK.bakeBloomKnee,
  strength: LOOK.bakeBloomStrength,
  narrow: LOOK.bakeBloomNarrow,
  wide: LOOK.bakeBloomWide,
  curve: LOOK.bakeCurve,
  saturation: LOOK.bakeSaturation,
  maxBright: 12.0,
};

function makeRT(w, h, halfFloat, samples, depthBuffer) {
  const rt = new THREE.WebGLRenderTarget(w, h, {
    type: halfFloat ? THREE.HalfFloatType : THREE.UnsignedByteType,
    format: THREE.RGBAFormat,
    minFilter: THREE.LinearFilter,
    magFilter: THREE.LinearFilter,
    depthBuffer: !!depthBuffer,
    stencilBuffer: false,
    generateMipmaps: false,
    samples: samples || 0,
  });
  rt.texture.generateMipmaps = false;
  return rt;
}

function setupPost(ctx) {
  const params = Object.assign({}, POST_PARAMS, ctx.bakeActive ? BAKED_POST_PARAMS : null);
  const p = {
    enabled: true,
    params,
    sceneRT: makeRT(1, 1, true, 4, true),
    half: [makeRT(1, 1, true, 0), makeRT(1, 1, true, 0), makeRT(1, 1, true, 0)],
    quarter: [makeRT(1, 1, true, 0), makeRT(1, 1, true, 0), makeRT(1, 1, true, 0)],
    quad: null,
    brightMat: null,
    copyMat: null,
    blurMat: null,
    compMat: null,
    halfStep: new THREE.Vector2(1, 1),
    quarterStep: new THREE.Vector2(1, 1),
  };
  p.sceneRT.texture.name = 'AmpSceneHDR';
  ctx.post = p;

  const raw = (frag, uniforms) => new THREE.RawShaderMaterial({
    vertexShader: FS_VERT,
    fragmentShader: frag,
    uniforms,
    depthTest: false,
    depthWrite: false,
    blending: THREE.NoBlending,
  });

  p.brightMat = raw(BRIGHT_FRAG, {
    tScene: { value: null },
    uThreshold: { value: params.threshold },
    uKnee: { value: params.knee },
    uMaxBright: { value: params.maxBright },
  });
  p.copyMat = raw(COPY_FRAG, { tInput: { value: null } });
  p.blurMat = raw(BLUR_FRAG, { tInput: { value: null }, uStep: { value: new THREE.Vector2() } });
  p.compMat = raw(COMPOSITE_FRAG, {
    tScene: { value: null },
    tNarrow: { value: null },
    tWide: { value: null },
    uExposure: { value: ctx.bakeActive ? LOOK.bakeExposure : LOOK.exposure },
    uBloomStrength: { value: params.strength },
    uBloomNarrow: { value: params.narrow },
    uBloomWide: { value: params.wide },
    uCurve: { value: params.curve },
    uSaturation: { value: params.saturation },
    uToneMode: { value: ctx.bakeActive ? 1 : 0 },
  });
  p.quad = new FullScreenQuad(p.brightMat);

  resizePost(ctx);
}

function resizePost(ctx) {
  const p = ctx.post;
  if (!p) return;
  const r = ctx.renderer;
  const size = r.getDrawingBufferSize(new THREE.Vector2());
  const W = Math.max(1, Math.floor(size.x));
  const H = Math.max(1, Math.floor(size.y));
  p.sceneRT.setSize(W, H);
  const hw = Math.max(1, Math.ceil(W / 2));
  const hh = Math.max(1, Math.ceil(H / 2));
  const qw = Math.max(1, Math.ceil(hw / 2));
  const qh = Math.max(1, Math.ceil(hh / 2));
  for (const rt of p.half) rt.setSize(hw, hh);
  for (const rt of p.quarter) rt.setSize(qw, qh);
  p.halfStep.set(1 / hw, 1 / hh);
  p.quarterStep.set(1 / qw, 1 / qh);
}

function renderPost(ctx) {
  const p = ctx.post;
  const r = ctx.renderer;
  const q = p.quad;
  const U = (mat, name) => mat.uniforms[name];

  const prevAutoClear = r.autoClear;
  r.autoClear = true;

  /* 1. 场景 → 线性 HDR（不应用 tone mapping，由最后的合成统一做） */
  r.setRenderTarget(p.sceneRT);
  r.clear();
  r.render(ctx.scene, ctx.camera);

  /* 2. 高光提取（1/2 分辨率） */
  const prm = p.params;
  U(p.brightMat, 'tScene').value = p.sceneRT.texture;
  U(p.brightMat, 'uThreshold').value = prm.threshold;
  U(p.brightMat, 'uKnee').value = prm.knee;
  U(p.brightMat, 'uMaxBright').value = prm.maxBright;
  q.material = p.brightMat;
  r.setRenderTarget(p.half[0]);
  r.clear();
  q.render(r);

  /* 3. 窄半径高斯模糊（1/2 分辨率 H → V） */
  q.material = p.blurMat;
  U(p.blurMat, 'tInput').value = p.half[0].texture;
  U(p.blurMat, 'uStep').value.set(p.halfStep.x, 0);
  r.setRenderTarget(p.half[1]);
  r.clear();
  q.render(r);

  U(p.blurMat, 'tInput').value = p.half[1].texture;
  U(p.blurMat, 'uStep').value.set(0, p.halfStep.y);
  r.setRenderTarget(p.half[2]);
  r.clear();
  q.render(r);

  /* 4. 降采样到 1/4 再做一次宽半径模糊（H → V） */
  q.material = p.copyMat;
  U(p.copyMat, 'tInput').value = p.half[2].texture;
  r.setRenderTarget(p.quarter[0]);
  r.clear();
  q.render(r);

  q.material = p.blurMat;
  U(p.blurMat, 'tInput').value = p.quarter[0].texture;
  U(p.blurMat, 'uStep').value.set(p.quarterStep.x, 0);
  r.setRenderTarget(p.quarter[1]);
  r.clear();
  q.render(r);

  U(p.blurMat, 'tInput').value = p.quarter[1].texture;
  U(p.blurMat, 'uStep').value.set(0, p.quarterStep.y);
  r.setRenderTarget(p.quarter[2]);
  r.clear();
  q.render(r);

  /* 5. 合成到默认帧缓冲（透明背景仍保持 alpha=0） */
  U(p.compMat, 'tScene').value = p.sceneRT.texture;
  U(p.compMat, 'tNarrow').value = p.half[2].texture;
  U(p.compMat, 'tWide').value = p.quarter[2].texture;
  U(p.compMat, 'uExposure').value = r.toneMappingExposure;
  U(p.compMat, 'uBloomStrength').value = prm.strength;
  U(p.compMat, 'uBloomNarrow').value = prm.narrow;
  U(p.compMat, 'uBloomWide').value = prm.wide;
  U(p.compMat, 'uCurve').value = prm.curve;
  U(p.compMat, 'uSaturation').value = prm.saturation;
  U(p.compMat, 'uToneMode').value = ctx.bakeActive ? 1 : 0;
  q.material = p.compMat;
  r.setRenderTarget(null);
  r.clear();
  q.render(r);

  r.autoClear = prevAutoClear;
}

function disposePost(ctx) {
  const p = ctx.post;
  if (!p) return;
  if (p.sceneRT) p.sceneRT.dispose();
  for (const rt of p.half) rt.dispose();
  for (const rt of p.quarter) rt.dispose();
  if (p.quad) p.quad.dispose();
  if (p.brightMat) p.brightMat.dispose();
  if (p.copyMat) p.copyMat.dispose();
  if (p.blurMat) p.blurMat.dispose();
  if (p.compMat) p.compMat.dispose();
  ctx.post = null;
}

/* ==========================================================================
   取景 / 渲染
   ========================================================================== */
function applyPose(ctx, frame) {
  const t = clamp(frame / FPS, 0, Math.max(0, ctx.maxDur - 1e-4));
  /* LoopOnce 播完后 action 会 paused，setTime 前必须复位，否则姿态瞬间弹回起点 */
  for (const a of ctx.actions) {
    a.paused = false;
    a.enabled = true;
  }
  if (ctx.mixer) ctx.mixer.setTime(t);
  ctx.root.updateMatrixWorld(true);

  /* 烘焙贴图逐帧混合：按 LUT 权重 + 采样槽位绑定的套件贴图（多套覆盖灯光动画）。
     调试时可用 _debug.applyLook({bakeMix:[a,b,c]}) 锁定权重。
     渐进加载期间：未加载套件按中心帧距离用最近的已加载套件顶替（权重不变 → 等价归一到可用套）。 */
  if (ctx.bakeActive && ctx.bake) {
    const bk = ctx.bake;
    const f = clamp(frame, 1, FRAME1);
    if (bk.override) {
      bk.weights.value.set(bk.override[0] || 0, bk.override[1] || 0, bk.override[2] || 0);
    } else {
      const w = bakeWeightsAt(bk, f);
      bk.weights.value.set(w[0], w[1], w[2]);
    }
    /* 槽位 → 套件索引（四舍五入到整数帧；交叉淡入淡出边界两侧权重为 0/1，切换无跳变） */
    const rf = clamp(Math.round(f), 0, FRAME1) * 3;
    const s0 = bk.slots[rf] | 0, s1 = bk.slots[rf + 1] | 0, s2 = bk.slots[rf + 2] | 0;
    const r0 = bakeNearestAvailSlot(bk, s0), r1 = bakeNearestAvailSlot(bk, s1), r2 = bakeNearestAvailSlot(bk, s2);
    const key = s0 + ',' + s1 + ',' + s2 + '|' + r0 + ',' + r1 + ',' + r2 + '|' + bk._rev;
    if (bk._slotKey !== key) {
      bk._slotKey = key;
      bk._resolvedKey = r0 + ',' + r1 + ',' + r2;
      bk._rawKey = s0 + ',' + s1 + ',' + s2;
      for (const bd of ctx.bakeBinds) {
        const tb = bd.texBySet;
        bd.mat.map = tb[r0] || bd.base;
        bd.uBakeT1.value = tb[r1] || bd.base;
        bd.uBakeT2.value = tb[r2] || bd.base;
      }
    }
  }

  const camNode = ctx.camNode;
  const cam = ctx.camera;
  if (ORBIT_CAM.length >= 14) {
    /* 解析轨道相机：逐帧线性插值位置 + slerp 四元数（24fps 采样自 C2 连续曲线，亚帧过渡平滑） */
    const fi = clamp(frame, FRAME0, FRAME1) - FRAME0;
    const nCam = (ORBIT_CAM.length / 7) | 0;
    const i0 = Math.min(nCam - 1, Math.floor(fi));
    const i1 = Math.min(nCam - 1, i0 + 1);
    const ft = clamp(fi - i0, 0, 1);
    const a = i0 * 7; const b = i1 * 7;
    cam.position.set(
      ORBIT_CAM[a] + (ORBIT_CAM[b] - ORBIT_CAM[a]) * ft,
      ORBIT_CAM[a + 1] + (ORBIT_CAM[b + 1] - ORBIT_CAM[a + 1]) * ft,
      ORBIT_CAM[a + 2] + (ORBIT_CAM[b + 2] - ORBIT_CAM[a + 2]) * ft
    );
    _qOrbitA.set(ORBIT_CAM[a + 3], ORBIT_CAM[a + 4], ORBIT_CAM[a + 5], ORBIT_CAM[a + 6]);
    _qOrbitB.set(ORBIT_CAM[b + 3], ORBIT_CAM[b + 4], ORBIT_CAM[b + 5], ORBIT_CAM[b + 6]);
    cam.quaternion.slerpQuaternions(_qOrbitA, _qOrbitB, ft);
  } else {
    camNode.getWorldPosition(cam.position);
    camNode.getWorldQuaternion(cam.quaternion);
  }
  const baseFov = camNode.fov || 22.9;
  const aspect = ctx.width / Math.max(1, ctx.height);
  /* 宽屏/16:10（含 1440×900）保持 Blender 原始 50mm 镜头不变；
     竖屏/窄屏（平板竖放、手机）按 16:10 的水平视场等比例放大垂直 FOV，
     保证整机仍在画面内，不会只露出半台机器。 */
  if (aspect < NARROW_REF_ASPECT - 0.002) {
    const half = Math.tan((baseFov * Math.PI) / 360) * (NARROW_REF_ASPECT / aspect);
    cam.fov = Math.min(100, (2 * Math.atan(half) * 180) / Math.PI);
  } else {
    cam.fov = baseFov;
  }
  cam.near = camNode.near || 0.05;
  cam.far = camNode.far || 200;
  cam.zoom = 1;
  cam.aspect = aspect;
  cam.updateProjectionMatrix();
  cam.updateMatrixWorld(true);
}

/* ---------------- 01 地面副标题（三维空间里的地面文字：透视与遮挡由场景自然处理；只在首段显示） ---------------- */
function setupGroundTitle(ctx) {
  if (!ctx || ctx.groundTitle) return;
  var scene = ctx.scene;
  if (!scene) return;
  var aEl = document.querySelector('.hero-ground .hg-author');
  var pEl = document.querySelector('.hero-ground .hg-project');
  var author = (aEl && aEl.textContent || '').trim();
  var project = (pEl && pEl.textContent || '').trim();
  if (!author && !project) return;

  /* 世界坐标（frame 1 机位投影反推）：两行分别贴地，z0 远 z1 近 */
  var defs = [
    { text: author.toUpperCase(), color: 'rgba(232,238,248,0.10)', z0: 0.24, z1: 0.94, w: 1.95 },
    { text: project.toUpperCase(), color: 'rgba(232,163,61,0.13)', z0: 1.00, z1: 1.65, w: 1.53 }
  ];
  var group = new THREE.Group();
  group.name = 'groundTitle';
  var mats = [];
  var makeTex = function (text, color, aspect) {
    var cw = 2048, ch = Math.max(64, Math.round(2048 / aspect));
    var c = document.createElement('canvas');
    c.width = cw; c.height = ch;
    var g = c.getContext('2d');
    var tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = (ctx.renderer && ctx.renderer.capabilities)
      ? Math.min(8, ctx.renderer.capabilities.getMaxAnisotropy()) : 1;
    tex.minFilter = THREE.LinearMipmapLinearFilter;
    tex.magFilter = THREE.LinearFilter;
    var draw = function () {
      g.clearRect(0, 0, cw, ch);
      var fs = Math.round(cw * 0.16);
      g.font = '800 ' + fs + 'px "MiSans Web", "MiSans", sans-serif';
      var tw = g.measureText(text).width || 1;
      fs = Math.max(10, Math.floor(fs * (cw * 0.92) / tw));
      g.font = '800 ' + fs + 'px "MiSans Web", "MiSans", sans-serif';
      var m = g.measureText(text);
      var inkH = (m.actualBoundingBoxAscent || fs * 0.72) + (m.actualBoundingBoxDescent || 0);
      var ky = (ch * 0.74) / Math.max(1, inkH);
      g.save();
      g.translate(cw / 2, ch / 2);
      g.scale(1, ky);
      g.textAlign = 'center';
      g.textBaseline = 'middle';
      g.fillStyle = color;
      g.fillText(text, 0, 0);
      g.restore();
      tex.needsUpdate = true;
    };
    draw();
    if (document.fonts && document.fonts.load) {
      document.fonts.load('800 40px "MiSans Web"').then(function () { draw(); }).catch(function () {});
    }
    return tex;
  };
  defs.forEach(function (d) {
    if (!d.text) return;
    var depth = d.z1 - d.z0;
    var aspect = d.w / depth;
    var tex = makeTex(d.text, d.color, aspect);
    var geo = new THREE.PlaneGeometry(d.w, depth);
    var mat = new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false, depthTest: true, toneMapped: false });
    var mesh = new THREE.Mesh(geo, mat);
    mesh.rotation.x = -Math.PI / 2;
    mesh.position.set(0, 0.002, (d.z0 + d.z1) / 2);
    mesh.renderOrder = 3;
    mesh.frustumCulled = false;
    group.add(mesh);
    mats.push(mat);
  });
  /* 模型底部投到地面/副标题上的接触阴影（盖在副标题上方，往下渐隐） */
  (function () {
    var sc = document.createElement('canvas');
    sc.width = 16; sc.height = 512;
    var sg = sc.getContext('2d');
    var grad = sg.createLinearGradient(0, 0, 0, 512);
    grad.addColorStop(0, 'rgba(0,0,0,0.88)');
    grad.addColorStop(0.30, 'rgba(0,0,0,0.64)');
    grad.addColorStop(0.62, 'rgba(0,0,0,0.28)');
    grad.addColorStop(1, 'rgba(0,0,0,0)');
    sg.fillStyle = grad;
    sg.fillRect(0, 0, 16, 512);
    var stex = new THREE.CanvasTexture(sc);
    stex.colorSpace = THREE.SRGBColorSpace;
    var smat = new THREE.MeshBasicMaterial({ map: stex, transparent: true, depthWrite: false, depthTest: true, toneMapped: false });
    var sgeo = new THREE.PlaneGeometry(2.8, 0.90);
    var sMesh = new THREE.Mesh(sgeo, smat);
    sMesh.rotation.x = -Math.PI / 2;
    sMesh.position.set(0, 0.004, 0.05 + 0.90 / 2);
    sMesh.renderOrder = 4;
    sMesh.frustumCulled = false;
    group.add(sMesh);
    mats.push(smat);
  })();
  /* ---------- 02 理念：标题贴地（逆时针旋转 90°）：两列中文，沿世界 -Z 方向读 ---------- */
  var group2 = new THREE.Group();
  group2.name = 'groundTitle2';
  group2.rotation.y = Math.PI / 2;   /* 本地 +X（文字方向）→ 世界 -Z；本地 +Z（换列）→ 世界 +X */
  var mats2 = [];
  var defs2 = [
    { text: '\u7235\u58eb\u7684\u81ea\u7531\u5ea6', color: 'rgba(232,238,248,0.12)', xw: -0.45, z0: 0.55, z1: 1.15, d: 0.20 },
    { text: '\u4e0d\u540c\u4e8e\u6c1b\u56f4\u7535\u5b50\u6216\u6b4c\u5355', color: 'rgba(232,163,61,0.13)', xw: -0.12, z0: 0.40, z1: 1.20, d: 0.20 }
  ];
  defs2.forEach(function (d) {
    var W = d.z1 - d.z0;
    var aspect = W / d.d;
    var tex = makeTex(d.text, d.color, aspect);
    var geo = new THREE.PlaneGeometry(W, d.d);
    var mat = new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false, depthTest: true, toneMapped: false });
    var mesh = new THREE.Mesh(geo, mat);
    mesh.rotation.x = -Math.PI / 2;
    /* 世界: x = local z + gx(0), z = -local x + gz(0) → local z = xw, local x = -(z0+z1)/2 */
    mesh.position.set(-(d.z0 + d.z1) / 2, 0.002, d.xw);
    mesh.renderOrder = 3;
    mesh.frustumCulled = false;
    group2.add(mesh);
    mats2.push(mat);
  });
  scene.add(group2);
  ctx.groundTitle2 = { group: group2, mats: mats2, lastK: -1 };

  scene.add(group);
  ctx.groundTitle = { group: group, mats: mats, lastK: -1 };
}

function updateGroundTitle(ctx, frame) {
  var gt = ctx && ctx.groundTitle;
  if (!gt) return;
  var f = Number(frame) || 1;
  var k = Math.max(0, Math.min(1, (20 - f) / 12));   /* ≤8 全显，20 之后隐去 */
  if (gt.lastK !== k) {
    gt.lastK = k;
    gt.group.visible = k > 0.002;
    for (var i = 0; i < gt.mats.length; i++) gt.mats[i].opacity = k;
  }
  var g2 = ctx.groundTitle2;
  if (g2) {
    var inK = Math.max(0, Math.min(1, (f - 22) / 10));
    var outK = Math.max(0, Math.min(1, (80 - f) / 8));
    var k2 = Math.min(inK, outK);
    if (g2.lastK !== k2) {
      g2.lastK = k2;
      g2.group.visible = k2 > 0.002;
      for (var j = 0; j < g2.mats.length; j++) g2.mats[j].opacity = k2;
    }
  }
}

function renderNow(ctx, frame) {
  if (!ctx || ctx.disposed || !ctx.ready) return;
  ctx.frame = frame;
  const t0 = perfNow();
  applyPose(ctx, frame);
  updateGroundTitle(ctx, frame);
  if (ctx.post && ctx.post.enabled) renderPost(ctx);
  else ctx.renderer.render(ctx.scene, ctx.camera);
  noteRenderCost(ctx, perfNow() - t0);
}

function resize(ctx, force) {
  if (!ctx || ctx.disposed) return;
  const c = ctx.canvas;
  const w = Math.max(1, Math.round(c.clientWidth || window.innerWidth || 1));
  const h = Math.max(1, Math.round(c.clientHeight || window.innerHeight || 1));
  const dpr = resolveDpr(ctx);
  if (!force && w === ctx.width && h === ctx.height && dpr === ctx.dpr) return;
  ctx.width = w;
  ctx.height = h;
  ctx.dpr = dpr;
  ctx.renderer.setPixelRatio(dpr);
  ctx.renderer.setSize(w, h, false);
  ctx.camera.aspect = w / h;
  ctx.camera.updateProjectionMatrix();
  resizePost(ctx);
  if (ctx.ready) renderNow(ctx, ctx.frame);
}

/* ==========================================================================
   公开方法
   ========================================================================== */
function setFrame(f) {
  let v = Number(f);
  if (!isFinite(v)) v = FRAME0;
  v = clamp(v, FRAME0, FRAME1);
  pendingFrame = v;

  if (!current) {
    api.frame = v;
    api.progress = (v - FRAME0) / (FRAME1 - FRAME0);
    return v;
  }
  current.frame = v;
  api.frame = v;
  api.progress = (v - FRAME0) / (FRAME1 - FRAME0);
  /* 撞到未加载的烘焙套件：把该套件的后台加载任务提到队列最前，尽快替换掉顶替套 */
  if (current.bakeActive && current.bake) prioritizeBakeSetsForFrame(current, v);
  if (current.ready) renderNow(current, v);
  return v;
}

function scrub(p) {
  let v = Number(p);
  if (!isFinite(v)) v = 0;
  v = clamp(v, 0, 1);
  return setFrame(FRAME0 + (FRAME1 - FRAME0) * v);
}

function setTime(t) {
  let v = Number(t);
  if (!isFinite(v)) v = 0;
  return setFrame(clamp(v, 0, FRAME1 / FPS) * FPS);
}

function dispose() {
  if (current) disposeCtx(current);
}

function disposeCtx(ctx) {
  if (!ctx || ctx.disposed) return;
  const isCurrent = current === ctx;
  if (isCurrent) current = null;
  ctx.disposed = true;
  ctx.ready = false;
  if (isCurrent) {
    api.ready = false;
    api.mounting = false;
  }

  if (ctx.ro) { ctx.ro.disconnect(); ctx.ro = null; }
  if (ctx.onWinResize) { window.removeEventListener('resize', ctx.onWinResize); ctx.onWinResize = null; }
  if (ctx._paintRaf) { try { cancelAnimationFrame(ctx._paintRaf); } catch (_) {} ctx._paintRaf = 0; }
  if (ctx.adaptive) ctx.adaptive.paintPending = false;
  if (ctx.mixer) { ctx.mixer.stopAllAction(); ctx.mixer.uncacheRoot(ctx.root); }

  if (ctx.scene) {
    const mats = new Set();
    const geos = new Set();
    const texs = new Set();
    ctx.scene.traverse((o) => {
      if (o.geometry) geos.add(o.geometry);
      if (o.material) {
        const ms = Array.isArray(o.material) ? o.material : [o.material];
        for (const m of ms) {
          mats.add(m);
          for (const k of ['map', 'alphaMap', 'roughnessMap', 'metalnessMap', 'normalMap', 'emissiveMap', 'clearcoatMap', 'clearcoatRoughnessMap', 'aoMap']) {
            if (m[k]) texs.add(m[k]);
          }
        }
      }
    });
    for (const g of geos) g.dispose();
    for (const m of mats) m.dispose();
    for (const t of texs) t.dispose();
  }
  if (ctx.contactShadow) {
    const t = ctx.contactShadow.material && ctx.contactShadow.material.alphaMap;
    if (t) t.dispose();
  }
  if (ctx.aoByMaterial) ctx.aoByMaterial.clear();
  disposeAoAssets(ctx.ao);
  ctx.ao = null;
  disposeBakeAssets(ctx.bake);
  ctx.bake = null;
  ctx.bakeActive = false;
  if (ctx.bakeMats) ctx.bakeMats.length = 0;
  if (ctx.bakeBinds) ctx.bakeBinds.length = 0;
  ctx.bakeFloor = null;
  disposePost(ctx);
  if (ctx.envRT) ctx.envRT.dispose();
  if (ctx.renderer) {
    /* 不调用 forceContextLoss：同一 canvas 上再次 mount 时还能复用 WebGL 上下文 */
    ctx.renderer.dispose();
  }
  if (isCurrent) api._debug = null;
}

/* 在线调参用（只改灯光/曝光，不重建场景）；最终参数已经写进上面的常量 */
function applyLook(ctx, patch) {
  if (!ctx || !patch) return;
  if (patch.exposure != null) ctx.renderer.toneMappingExposure = patch.exposure;
  if (patch.envIntensity != null) ctx.scene.environmentIntensity = patch.envIntensity;
  if (patch.envRotation != null) ctx.scene.environmentRotation.y = patch.envRotation;
  if (patch.post && patch.post) Object.assign(ctx.post.params, patch.post);
  if (ctx.post && patch.postEnabled != null) ctx.post.enabled = !!patch.postEnabled;
  if (ctx.bake) {
    if (patch.bakeMix != null) {
      if (patch.bakeMix === 'auto') ctx.bake.override = null;
      else if (Array.isArray(patch.bakeMix)) ctx.bake.override = patch.bakeMix.slice(0, 3);
    }
  }
  if (patch.aoIntensity != null && ctx.aoByMaterial) {
    for (const m of ctx.aoByMaterial.values()) m.aoMapIntensity = patch.aoIntensity;
  }
  if ((patch.aoDirectDiffuse != null || patch.aoDirectSpecular != null) && ctx.aoByMaterial) {
    for (const m of ctx.aoByMaterial.values()) {
      const u = m.userData && m.userData.ampAoUniforms;
      if (!u) continue;
      if (patch.aoDirectDiffuse != null && u.ampAoDirectDiffuse) u.ampAoDirectDiffuse.value = patch.aoDirectDiffuse;
      if (patch.aoDirectSpecular != null && u.ampAoDirectSpecular) u.ampAoDirectSpecular.value = patch.aoDirectSpecular;
    }
  }
  if (patch.lights) {
    for (const [name, l] of Object.entries(patch.lights)) {
      const light = ctx.lights[name];
      if (!light) continue;
      if (l.intensity != null) light.intensity = l.intensity;
      if (l.color != null) light.color.set(l.color);
      if (l.pos) { light.position.set(l.pos[0], l.pos[1], l.pos[2]); if (l.target) light.lookAt(l.target[0], l.target[1], l.target[2]); }
      if (l.w != null) light.width = l.w;
      if (l.h != null) light.height = l.h;
    }
  }
  if (patch.materials) {
    for (const [name, props] of Object.entries(patch.materials)) {
      const rec = ctx.materials.get(name);
      if (!rec) continue;
      for (const [k, v] of Object.entries(props)) {
        if (k === 'color') rec.mat.color.setRGB(v[0], v[1], v[2]);
        else if (k === 'envMapIntensity') rec.mat.envMapIntensity = v;
        else if (k in rec.mat) rec.mat[k] = v;
        if (rec.mat.uniforms && rec.mat.uniforms[k]) rec.mat.uniforms[k].value = v;
      }
      rec.mat.needsUpdate = true;
    }
  }
  renderNow(ctx, ctx.frame);
}

/* 暴露给测试 / 页面 */
window.AmpAnim = api;

export { mount, setFrame, scrub, dispose };
