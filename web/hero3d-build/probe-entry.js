// 探针入口：只把 three 的类和加载器挂到 window，用于快速看图/定朝向
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';

window.JUKE_PROBE = { THREE, GLTFLoader, RoomEnvironment };
