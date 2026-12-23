import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

/** DSH 组合包入口：按环境就绪情况把包内 creative_server.py 注册为 creative stdio MCP 服务。 */
export const name = 'dsh-creative';
export const inject = ['mcpManager'];

const PACKAGE_DIR = path.dirname(fileURLToPath(import.meta.url));
const SERVER_NAME = 'creative';
const MIN_PYTHON = [3, 10];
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
    return typeof manifest.version === 'string' && manifest.version ? manifest.version : '0.1.0';
  } catch {
    return '0.1.0';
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

function environmentReasons(paths) {
  const reasons = [];
  checkPython(paths.python, reasons);
  checkPackageFiles(reasons);
  return reasons;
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
    '1. 运行 setup.cmd。它会检查 Python 3.10+，在 %USERPROFILE%\\AI-Creative 下创建或复用 .venv，并安装、检查 requirements.txt 中的依赖。脚本不会删除已有虚拟环境。',
    '2. 环境就绪后，在 DSH 的“插件”页重新启用本插件（先停用再启用），或重启 DSH，让本插件重新检查环境并注册 creative 服务。',
    '3. 运行 start_web.cmd 启动本机网页。脚本固定监听 127.0.0.1，本插件不会自动运行它。',
    '4. 未配置 SILICONFLOW_API_KEY 时仍可读取样例和生成试排海报；真实生图和视频提交需要在数据目录的 .env 中配置密钥。',
    '',
    '服务重名处理：',
    '本插件不会停用、修改或注销其他插件或配置提供的 creative 服务。发现重名时，本插件保留原服务并暂不注册。',
    '请先在 DSH 的“插件”页停用占用 creative 的服务（例如 @local/creative-mcp），然后再次停用并启用本插件，或重启 DSH。',
    '若要恢复原服务，先停用本插件，再重新启用原服务。',
    '',
    '说明：',
    '- 停用本插件只会注销本插件通过 ctx.mcpManager.register 注册的 creative 服务；不会删除 %USERPROFILE%\\AI-Creative 下的数据、虚拟环境或样例。',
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

  // 先写入带版本和完整路径的安装指引；环境检查完成后再更新为最终结果和原因。
  writeGuide(paths, guideText(paths, '正在检查环境', [], '', true));

  const blockers = environmentReasons(paths);
  checkConflicts(ctx, blockers);

  // 先按当前检查结果写入安装指引，再决定是否注册服务。
  const initialState = blockers.length > 0
    ? '未注册（环境未就绪或 creative 服务名已被占用）'
    : '准备检查并注册 MCP 服务';
  const initialGuide = writeGuide(paths, guideText(paths, initialState, blockers, ''));

  if (blockers.length > 0) {
    log(`未注册 ${SERVER_NAME} 服务，保留现有配置；原因见 ${paths.guide}${initialGuide.ok ? '' : '（安装指引写入失败）'}`);
    return;
  }

  if (!initialGuide.ok) {
    log(`无法写入安装指引 ${paths.guide}：${initialGuide.error?.message ?? initialGuide.error}；暂不注册 ${SERVER_NAME} 服务`);
    return;
  }

  let dispose;

  try {
    dispose = ctx.mcpManager.register(SERVER_NAME, entryFor(paths));
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    writeGuide(paths, guideText(paths, '未注册（register 调用失败）', [], message));
    log(`注册 ${SERVER_NAME} 服务失败，未改动其他服务：${message}`);
    return;
  }

  try {
    // register 返回该注册的幂等 disposer；这里再绑定到本插件生命周期，
    // 停用时只调用本次注册自己的 disposer，不触碰其他插件或配置的 creative 服务。
    if (typeof ctx.effect === 'function') {
      ctx.effect(() => () => {
        try {
          dispose();
        } catch (error) {
          log(`注销 ${SERVER_NAME} 服务时出错：${error instanceof Error ? error.message : String(error)}`);
        }
      });
    }
  } catch (error) {
    try {
      dispose();
    } catch {
      // 已尽力撤销本次注册；继续报告生命周期绑定失败。
    }

    const message = error instanceof Error ? error.message : String(error);
    writeGuide(paths, guideText(paths, '未注册（生命周期绑定失败）', [], message));
    log(`绑定 ${SERVER_NAME} 服务生命周期失败，已撤销本次注册：${message}`);
    return;
  }

  const written = writeGuide(paths, guideText(paths, `已注册 MCP 服务：${SERVER_NAME}`, [], ''));

  if (!written.ok) {
    log(`服务已注册，但更新安装指引 ${paths.guide} 失败：${written.error?.message ?? written.error}`);
    return;
  }

  log(`已注册 ${SERVER_NAME} MCP 服务；安装指引：${paths.guide}`);
}
