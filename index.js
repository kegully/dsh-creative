import { spawn, spawnSync } from 'node:child_process';
import {
  closeSync,
  mkdirSync,
  mkdtempSync,
  openSync,
  readdirSync,
  readFileSync,
  rmSync,
  statSync,
  writeFileSync,
} from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

/** DSH 组合包入口：按环境就绪情况把包内 creative_server.py 注册为 creative stdio MCP 服务。 */
export const name = 'dsh-creative';
export const inject = ['mcpManager'];

const PACKAGE_DIR = path.dirname(fileURLToPath(import.meta.url));
const SERVER_NAME = 'creative';
const MIN_PYTHON = [3, 10];
const AUTO_SETUP_ENABLED = process.env.DSH_CREATIVE_AUTO_SETUP !== '0';
const SETUP_LOCK_MAX_AGE_MS = 20 * 60 * 1000;
const SETUP_WAIT_INTERVAL_MS = 4_000;
const REQUIRED_MODULES = ['PIL', 'fontTools', 'mcp', 'anyio', 'pydantic'];
const REQUIRED_FILES = [
  ['scripts/creative_server.py', 'MCP 服务脚本'],
  ['scripts/paths.py', '数据路径模块'],
  ['scripts/server.py', '网页与共享业务程序'],
  ['scripts/workbench_service.py', '共享业务入口'],
  ['scripts/poster_typography.py', '中文海报排版程序'],
  ['scripts/video_generation.py', '视频提示词程序'],
  ['assets/fonts/NotoSansSC-Variable.ttf', '排版字体 Noto Sans SC'],
  ['assets/fonts/ZCOOLXiaoWei-Regular.ttf', '排版字体 ZCOOL XiaoWei'],
  ['start_web.cmd', '本机网页启动脚本'],
];

const PYTHON_PROBE = [
  'import importlib, json, sys',
  'output = sys.argv[1]',
  'modules = ' + JSON.stringify(REQUIRED_MODULES),
  'missing = []',
  'for module in modules:',
  '    try:',
  '        importlib.import_module(module)',
  '    except Exception as error:',
  '        missing.append(module + ": " + type(error).__name__ + ": " + str(error))',
  'with open(output, "w", encoding="utf-8") as stream:',
  '    json.dump({"version": list(sys.version_info[:3]), "missing": missing}, stream)',
].join('\n');

function pluginVersion() {
  try {
    const manifest = JSON.parse(readFileSync(path.join(PACKAGE_DIR, 'package.json'), 'utf8'));
    return typeof manifest.version === 'string' && manifest.version ? manifest.version : '0.1.2';
  } catch {
    return '0.1.2';
  }
}

const PLUGIN_VERSION = pluginVersion();

function userHome() {
  if (process.platform === 'win32') {
    return process.env.USERPROFILE?.trim() || os.homedir();
  }

  return process.env.HOME?.trim() || os.homedir();
}

function currentPaths() {
  const aiHome = path.join(userHome(), 'AI-Creative');
  const dataOverride = process.env.AI_CREATIVE_DATA_DIR?.trim();

  return {
    aiHome,
    dataDir: dataOverride ? path.resolve(dataOverride) : path.join(aiHome, 'data'),
    python: process.platform === 'win32'
      ? path.join(aiHome, '.venv', 'Scripts', 'python.exe')
      : path.join(aiHome, '.venv', 'bin', 'python'),
    setupCmd: path.join(PACKAGE_DIR, 'setup.cmd'),
    startWebCmd: path.join(PACKAGE_DIR, 'start_web.cmd'),
    guide: path.join(aiHome, '安装指引.txt'),
    setupLog: path.join(aiHome, 'dsh-creative-setup.log'),
    setupLock: path.join(aiHome, '.dsh-creative-setup.lock'),
  };
}

function isFile(filePath) {
  try {
    return statSync(filePath).isFile();
  } catch {
    return false;
  }
}

function checkPython(python, reasons) {
  if (!isFile(python)) {
    reasons.push(`未找到虚拟环境解释器：${python}（请先运行 setup.cmd）`);
    return;
  }

  let probeDir;

  try {
    probeDir = mkdtempSync(path.join(os.tmpdir(), 'dsh-creative-env-'));
    const probeFile = path.join(probeDir, 'result.json');
    const probe = spawnSync(python, ['-c', PYTHON_PROBE, probeFile], {
      // 不通过管道捕获子进程输出；检查结果写入临时文件，避免受限运行环境无法创建管道。
      stdio: 'ignore',
      timeout: 20_000,
      windowsHide: true,
    });

    if (probe.error) {
      reasons.push(`无法运行虚拟环境解释器 ${python}：${probe.error.message}`);
      return;
    }

    if (probe.status !== 0) {
      reasons.push(`虚拟环境解释器检查失败（退出码 ${probe.status ?? '未知'}）：${python}`);
      return;
    }

    let result;

    try {
      result = JSON.parse(readFileSync(probeFile, 'utf8'));
    } catch (error) {
      reasons.push(`无法读取虚拟环境解释器的检查结果：${python}（${error.message}）`);
      return;
    }

    const version = Array.isArray(result?.version) ? result.version.map(Number) : [];
    const major = version[0];
    const minor = version[1];
    const tooOld = !Number.isInteger(major) || !Number.isInteger(minor)
      || major < MIN_PYTHON[0]
      || (major === MIN_PYTHON[0] && minor < MIN_PYTHON[1]);

    if (tooOld) {
      const label = version.length ? version.join('.') : '未知';
      reasons.push(`Python 版本为 ${label}，需要 ${MIN_PYTHON.join('.')} 或更高（${python}）`);
    }

    if (Array.isArray(result?.missing) && result.missing.length > 0) {
      reasons.push(`虚拟环境缺少或无法导入依赖：${result.missing.join('；')}`);
    }
  } catch (error) {
    reasons.push(`检查虚拟环境解释器时出错：${python}（${error instanceof Error ? error.message : String(error)}）`);
  } finally {
    if (probeDir) {
      try {
        rmSync(probeDir, { recursive: true, force: true });
      } catch {
        // 临时检查文件清理失败不影响环境检查结果。
      }
    }
  }
}

function checkPackageFiles(reasons) {
  for (const [relative, label] of REQUIRED_FILES) {
    if (!isFile(path.join(PACKAGE_DIR, relative))) {
      reasons.push(`组合包缺少${label}：${path.join(PACKAGE_DIR, relative)}`);
    }
  }
}

function checkConflicts(ctx, reasons) {
  try {
    const servers = typeof ctx.mcpManager.list === 'function' ? ctx.mcpManager.list() : [];
    const existing = Array.isArray(servers)
      ? servers.find((server) => server && server.name === SERVER_NAME)
      : undefined;

    if (existing) {
      const source = existing.configured ? '配置条目' : '已注册条目';
      const state = typeof existing.status?.state === 'string' ? existing.status.state : '未知';
      reasons.push(`服务名 ${SERVER_NAME} 已被 mcpManager 的现有${source}占用（状态：${state}）；本插件会保留原服务，不会改动或注销它`);
      return;
    }
  } catch {
    // list() 失败时仍由 register() 的校验兜底；不据此注销或修改任何现有服务。
  }

  try {
    const tools = typeof ctx.get === 'function' ? ctx.get('tools') : undefined;

    if (tools && typeof tools.get === 'function' && tools.get(`mcp__${SERVER_NAME}__get_project`)) {
      reasons.push(`工具命名空间 mcp__${SERVER_NAME}__ 已有现有服务注册的工具；本插件会保留原服务，不会改动或注销它`);
    }
  } catch {
    // 工具服务尚未挂载或查询失败时不阻断注册；register() 与服务名预留仍会保护原服务。
  }
}

function pythonEnvironmentReasons(paths) {
  const reasons = [];
  checkPython(paths.python, reasons);
  return reasons;
}

function packageEnvironmentReasons() {
  const reasons = [];
  checkPackageFiles(reasons);
  return reasons;
}

function bundledPythonCandidates() {
  const override = process.env.DSH_CREATIVE_BASE_PYTHON?.trim();

  if (override) {
    return [override];
  }

  const dshHome = process.env.DSH_HOME?.trim() || path.join(userHome(), '.dsh');
  const runtimesRoot = path.join(dshHome, 'dsh-runtimes');
  let names = [];

  try {
    names = readdirSync(runtimesRoot, { withFileTypes: true })
      .filter((entry) => entry.isDirectory())
      .map((entry) => entry.name);
  } catch {
    return [];
  }

  names.sort((left, right) => {
    const leftPrimary = left === 'dsh-primary-runtime';
    const rightPrimary = right === 'dsh-primary-runtime';

    if (leftPrimary !== rightPrimary) {
      return leftPrimary ? -1 : 1;
    }

    return left.localeCompare(right);
  });

  return names.map((name) => path.join(
    runtimesRoot,
    name,
    'dependencies',
    'python',
    process.platform === 'win32' ? 'python.exe' : path.join('bin', 'python'),
  ));
}

function findBundledPython() {
  for (const candidate of bundledPythonCandidates()) {
    if (isFile(candidate)) {
      return candidate;
    }
  }

  return null;
}

function setupEnvironment(basePython) {
  const env = {
    ...process.env,
    PYTHONUTF8: '1',
    PYTHONIOENCODING: 'utf-8',
  };

  if (basePython) {
    const pathKey = Object.keys(env).find((key) => key.toUpperCase() === 'PATH') || 'PATH';
    env[pathKey] = `${path.dirname(basePython)}${path.delimiter}${env[pathKey] || ''}`;
    env.AI_CREATIVE_BASE_PYTHON = basePython;
  }

  return env;
}

function setupLockActive(paths) {
  try {
    return Date.now() - statSync(paths.setupLock).mtimeMs < SETUP_LOCK_MAX_AGE_MS;
  } catch {
    return false;
  }
}

function acquireSetupLock(paths) {
  try {
    mkdirSync(paths.aiHome, { recursive: true });
  } catch {
    // 锁文件写入失败时按未获得锁处理，避免阻断插件。
  }

  const payload = `${JSON.stringify({ pid: process.pid, startedAt: new Date().toISOString() })}\n`;

  try {
    writeFileSync(paths.setupLock, payload, { encoding: 'utf8', flag: 'wx' });
    return true;
  } catch (error) {
    if (error?.code !== 'EEXIST' || setupLockActive(paths)) {
      return false;
    }

    try {
      rmSync(paths.setupLock, { force: true });
      writeFileSync(paths.setupLock, payload, { encoding: 'utf8', flag: 'wx' });
      return true;
    } catch {
      return false;
    }
  }
}

function releaseSetupLock(paths) {
  try {
    rmSync(paths.setupLock, { force: true });
  } catch {
    // 锁文件不存在或无法删除都不影响插件主体。
  }
}

function appendSetupLog(paths, message) {
  try {
    mkdirSync(paths.aiHome, { recursive: true });
    writeFileSync(paths.setupLog, `[${new Date().toISOString()}] ${message}\n`, {
      encoding: 'utf8',
      flag: 'a',
    });
  } catch {
    // 日志失败不阻断环境准备。
  }
}

function guideText(paths, state, blockers, registrationError, checking = false) {
  const lines = [
    'AI创意坊（dsh-creative）安装指引',
    '================================',
    '',
    `版本：${PLUGIN_VERSION}`,
    `安装位置：${PACKAGE_DIR}`,
    `用户目录：${paths.aiHome}`,
    `安装指引：${paths.guide}`,
    `setup.cmd：${paths.setupCmd}`,
    `start_web.cmd：${paths.startWebCmd}`,
    `Python 虚拟环境：${paths.python}`,
    `数据目录：${paths.dataDir}`,
    `自动安装日志：${paths.setupLog}`,
    `更新时间：${new Date().toISOString()}`,
    '',
    `当前状态：${state}`,
    '',
    `检查结果：${checking ? '正在检查' : blockers.length > 0 ? '未通过' : '通过'}`,
  ];

  if (blockers.length > 0) {
    lines.push('', '未注册原因：');

    for (const blocker of blockers) {
      lines.push(`- ${blocker}`);
    }
  }

  if (registrationError) {
    lines.push('', `注册调用失败：${registrationError}`);
  }

  lines.push(
    '',
    '使用步骤：',
    '1. Windows 下启用本插件时会自动检查 Python 3.10+；虚拟环境缺失时会使用系统 Python 或 DSH 自带 Python 运行时，自动运行 setup.cmd 创建或复用 %USERPROFILE%\\AI-Creative\\.venv 并安装 requirements.txt 中的依赖。请等待后台准备完成；若失败，请查阅上面的自动安装日志并手动运行 setup.cmd。脚本不会删除已有虚拟环境。',
    '2. 环境就绪后本插件会自动注册 creative MCP 服务；若仍未出现四个 mcp__creative__* 工具，请在 DSH 的“插件”页停用再启用本插件或重启 DSH，并打开新会话。',
    '3. 运行 start_web.cmd 启动本机网页。脚本固定监听 127.0.0.1，本插件不会自动运行它。',
    '4. 未配置 SILICONFLOW_API_KEY 时仍可读取样例和生成试排海报；真实生图和视频提交需要在数据目录的 .env 中配置密钥。',
    '5. 识别桥接已经随本组合包加载；如果之前单独启用了 ai-creative-workbench-bridge 或 project/dsh-bridge，请停用旧桥接，避免重复注册路由。',
    '',
    '服务重名处理：',
    '本插件不会停用、修改或注销其他插件或配置提供的 creative 服务。发现重名时，本插件保留原服务并暂不注册。',
    '请先在 DSH 的“插件”页停用占用 creative 的服务，然后再次停用并启用本插件，或重启 DSH。',
    '若要恢复原服务，先停用本插件，再重新启用原服务。',
    '',
    '说明：',
    '- 停用本插件只会注销本插件通过 ctx.mcpManager.register 注册的 creative 服务；不会删除 %USERPROFILE%\\AI-Creative 下的数据、虚拟环境或样例。',
    '- 设置环境变量 DSH_CREATIVE_AUTO_SETUP=0 可关闭自动环境准备。',
    '- 识别桥接的发现文件位于数据目录的 .runtime\\dsh-bridge.json；start_web.cmd 使用同一数据目录。',
    '- 网页与 MCP 服务分别启动，共用数据目录与项目索引。',
    '- 若本插件未注册服务，请先按上面的原因处理后重新启用插件。',
    '',
  );

  return lines.join('\r\n');
}

function writeGuide(paths, text) {
  try {
    mkdirSync(paths.aiHome, { recursive: true });
    writeFileSync(paths.guide, text, 'utf8');
    return { ok: true };
  } catch (error) {
    return { ok: false, error };
  }
}

function entryFor(paths) {
  return {
    transport: 'stdio',
    command: paths.python,
    args: [path.join(PACKAGE_DIR, 'scripts', 'creative_server.py')],
    cwd: PACKAGE_DIR,
    env: {
      AI_CREATIVE_DATA_DIR: paths.dataDir,
      PYTHONIOENCODING: 'utf-8',
      PYTHONUTF8: '1',
    },
    startupTimeoutMs: 30_000,
    toolCallTimeoutMs: 180_000,
  };
}

function log(message) {
  console.warn(`[dsh-creative] ${message}`);
}

export function apply(ctx) {
  const paths = currentPaths();
  let disposed = false;
  let mcpDispose = null;
  let setupChild = null;
  let setupLogFd = null;
  let waitTimer = null;

  const clearWaitTimer = () => {
    if (waitTimer) {
      clearTimeout(waitTimer);
      waitTimer = null;
    }
  };

  const disposeMcp = () => {
    if (!mcpDispose) {
      return;
    }

    const dispose = mcpDispose;
    mcpDispose = null;

    try {
      dispose();
    } catch (error) {
      log(`注销 ${SERVER_NAME} 服务时出错：${error instanceof Error ? error.message : String(error)}`);
    }
  };

  if (typeof ctx.effect === 'function') {
    ctx.effect(() => () => {
      disposed = true;
      clearWaitTimer();
      disposeMcp();
    });
  }

  const collectBlockers = () => {
    const packageReasons = packageEnvironmentReasons();
    const pythonReasons = pythonEnvironmentReasons(paths);
    const conflictReasons = [];
    checkConflicts(ctx, conflictReasons);

    return {
      packageReasons,
      pythonReasons,
      conflictReasons,
      blockers: [...packageReasons, ...pythonReasons, ...conflictReasons],
    };
  };

  const writeGuideState = (state, blockers, registrationError = '') => {
    const written = writeGuide(paths, guideText(paths, state, blockers, registrationError));

    if (!written.ok) {
      log(`无法写入安装指引 ${paths.guide}：${written.error?.message ?? written.error}`);
    }

    return written;
  };

  const tryRegister = () => {
    if (disposed || mcpDispose) {
      return false;
    }

    const details = collectBlockers();

    if (details.blockers.length > 0) {
      writeGuideState('未注册（环境未就绪或 creative 服务名已被占用）', details.blockers);
      log(`未注册 ${SERVER_NAME} 服务，保留现有配置；原因见 ${paths.guide}`);
      return false;
    }

    let dispose;

    try {
      dispose = ctx.mcpManager.register(SERVER_NAME, entryFor(paths));
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      writeGuideState('未注册（register 调用失败）', [], message);
      log(`注册 ${SERVER_NAME} 服务失败，未改动其他服务：${message}`);
      return false;
    }

    mcpDispose = () => {
      try {
        dispose();
      } catch (error) {
        log(`注销 ${SERVER_NAME} 服务时出错：${error instanceof Error ? error.message : String(error)}`);
      }
    };

    const written = writeGuideState(`已注册 MCP 服务：${SERVER_NAME}`, []);

    if (!written.ok) {
      log(`服务已注册，但更新安装指引 ${paths.guide} 失败：${written.error?.message ?? written.error}`);
      return true;
    }

    log(`已注册 ${SERVER_NAME} MCP 服务；安装指引：${paths.guide}`);
    return true;
  };

  const waitForOtherSetup = (startedAt = Date.now()) => {
    if (disposed || setupChild) {
      return;
    }

    clearWaitTimer();
    const details = collectBlockers();

    if (details.blockers.length === 0) {
      tryRegister();
      return;
    }

    if (!setupLockActive(paths) || Date.now() - startedAt > SETUP_LOCK_MAX_AGE_MS) {
      writeGuideState('未注册（等待自动环境准备结束）', details.blockers);
      log(`等待自动环境准备结束后环境仍未就绪；原因见 ${paths.guide}`);
      return;
    }

    writeGuideState('正在等待另一个自动环境准备进程完成', details.blockers);
    waitTimer = setTimeout(() => {
      waitTimer = null;
      waitForOtherSetup(startedAt);
    }, SETUP_WAIT_INTERVAL_MS);
  };

  const finishAutoSetup = (code, error) => {
    setupChild = null;

    if (setupLogFd !== null) {
      try {
        closeSync(setupLogFd);
      } catch {
        // 关闭日志文件失败不影响后续环境检查。
      }
      setupLogFd = null;
    }

    releaseSetupLock(paths);

    if (disposed) {
      return;
    }

    if (error) {
      appendSetupLog(paths, `自动准备失败：${error.message ?? error}`);
    } else {
      appendSetupLog(paths, `自动准备结束，退出码：${code === null ? '未知' : code}`);
    }

    const details = collectBlockers();

    if (details.blockers.length === 0) {
      tryRegister();
      return;
    }

    let state;

    if (error) {
      state = '未注册（自动环境准备启动失败）';
    } else if (code === 0) {
      state = '未注册（自动环境准备完成但 Python 环境检查未通过）';
    } else {
      state = `未注册（自动环境准备失败，退出码 ${code === null ? '未知' : code}）`;
    }

    writeGuideState(state, details.blockers);
    log(`${state}；详见 ${paths.setupLog} 和 ${paths.guide}`);
  };

  const startAutoSetup = () => {
    if (disposed || setupChild || !AUTO_SETUP_ENABLED) {
      return false;
    }

    if (process.platform !== 'win32' || !isFile(paths.setupCmd)) {
      return false;
    }

    if (!acquireSetupLock(paths)) {
      log('检测到另一个自动环境准备进程，等待其完成');
      waitForOtherSetup();
      return true;
    }

    const basePython = findBundledPython();
    appendSetupLog(
      paths,
      `开始自动准备 Python 环境；base=${basePython || '系统 Python'}；setup=${paths.setupCmd}`,
    );

    let logFd;

    try {
      logFd = openSync(paths.setupLog, 'a');
    } catch (error) {
      releaseSetupLock(paths);
      const message = error instanceof Error ? error.message : String(error);
      log(`无法打开自动安装日志 ${paths.setupLog}：${message}`);
      writeGuideState('未注册（无法打开自动环境准备日志）', collectBlockers().blockers, message);
      return false;
    }

    let child;

    try {
      child = spawn('cmd.exe', ['/d', '/c', 'call', paths.setupCmd], {
        cwd: PACKAGE_DIR,
        env: setupEnvironment(basePython),
        windowsHide: true,
        stdio: ['ignore', logFd, logFd],
      });
    } catch (error) {
      try {
        closeSync(logFd);
      } catch {
        // 忽略日志文件关闭失败。
      }
      releaseSetupLock(paths);
      const message = error instanceof Error ? error.message : String(error);
      appendSetupLog(paths, `无法启动自动环境准备：${message}`);
      writeGuideState('未注册（无法启动自动环境准备）', collectBlockers().blockers, message);
      return false;
    }

    setupChild = child;
    setupLogFd = logFd;
    let finished = false;

    const finishOnce = (code, error) => {
      if (finished) {
        return;
      }

      finished = true;
      finishAutoSetup(code, error);
    };

    child.on('error', (error) => finishOnce(null, error));
    child.on('exit', (code, signal) => finishOnce(code, signal ? new Error(`signal ${signal}`) : null));
    return true;
  };

  // 先写入带版本和完整路径的安装指引；环境检查完成后再更新为最终结果和原因。
  writeGuide(paths, guideText(paths, '正在检查环境', [], '', true));

  const details = collectBlockers();
  writeGuideState(
    details.blockers.length > 0
      ? '未注册（环境未就绪或 creative 服务名已被占用）'
      : '准备检查并注册 MCP 服务',
    details.blockers,
  );

  if (details.blockers.length === 0) {
    tryRegister();
    return;
  }

  const canAutoSetup = AUTO_SETUP_ENABLED
    && process.platform === 'win32'
    && details.packageReasons.length === 0
    && details.conflictReasons.length === 0
    && details.pythonReasons.length > 0
    && isFile(paths.setupCmd);

  if (!canAutoSetup) {
    log(`未注册 ${SERVER_NAME} 服务，保留现有配置；原因见 ${paths.guide}`);
    return;
  }

  if (setupLockActive(paths)) {
    log('自动环境准备已在进行，等待其完成');
    waitForOtherSetup();
    return;
  }

  if (startAutoSetup()) {
    if (setupChild) {
      writeGuideState('正在自动准备 Python 环境（后台安装依赖）', details.blockers);
      log(`正在自动准备 Python 环境，日志：${paths.setupLog}`);
    }
    return;
  }

  log(`未注册 ${SERVER_NAME} 服务，自动环境准备未能启动；原因见 ${paths.guide}`);
}
