package com.codedefect.server.service;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.lang.management.ManagementFactory;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.time.Instant;
import java.time.LocalTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.SpringApplication;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.stereotype.Service;

/**
 * 服务编排服务：页面上一键检测 / 启动 / 重启核心服务进程。
 *
 * 可控范围说明：
 * - AI Engine（FastAPI :8000）：由本服务通过 ProcessBuilder 托管启动（uvicorn），
 *   支持 启动 / 重启（停止托管进程或端口占用进程后重新拉起）；
 * - Spring Boot Backend（:8080）：即当前进程自身，页面请求可达即证明其运行中，
 *   「启动」为幂等操作（已运行则提示）；「停止」采用延迟 2 秒优雅自我退出
 *   （响应先返回，不中断当前请求），退出后需通过部署脚本重新启动；
 *   「重启」不支持（自我终止后页面无法远程拉起后端）。
 *
 * 安全与稳定性：
 * - 端口占用检测用 ServerSocket 试绑定（跨平台、无需外部命令）；
 * - 托管进程输出由守护线程异步读取（防止管道缓冲写满导致子进程阻塞）；
 * - 重启非托管进程时通过 netstat 定位 LISTENING 进程 PID 后 taskkill（Windows）。
 */
@Service
public class ServiceLauncherService {

    private static final Logger log = LoggerFactory.getLogger(ServiceLauncherService.class);

    /** Spring Boot 后端端口 */
    public static final int SERVER_PORT = 8080;

    /** AI Engine（FastAPI）端口 */
    public static final int ENGINE_PORT = 8000;

    /** 启动等待上限：500ms × 60 = 30s */
    private static final long START_WAIT_INTERVAL_MS = 500;
    private static final int START_WAIT_MAX_RETRY = 60;

    /** 停止后等待端口释放上限：500ms × 10 = 5s */
    private static final long STOP_WAIT_INTERVAL_MS = 500;
    private static final int STOP_WAIT_MAX_RETRY = 10;

    /** 内存日志环形缓冲上限（行） */
    private static final int LOG_BUFFER_MAX_LINES = 200;

    private static final DateTimeFormatter LOG_TIME_FORMAT =
            DateTimeFormatter.ofPattern("HH:mm:ss").withZone(ZoneId.systemDefault());

    /** AI Engine 工作目录（默认仓库相对路径，可用配置覆盖，无需修改 application.yml） */
    @Value("${service.engine.workdir:../code-defect-engine}")
    private String engineWorkdir;

    /** AI Engine 虚拟环境 Python 解释器（相对引擎工作目录） */
    @Value("${service.engine.python:.venv/Scripts/python.exe}")
    private String enginePython;

    /** 页面托管启动的引擎进程（外部手动启动时为 null） */
    private volatile Process managedEngineProcess;

    /** 主应用上下文（用于「停止服务」延迟优雅退出） */
    @Autowired
    private ConfigurableApplicationContext applicationContext;

    /** 托管进程启动时刻（用于运行时长展示；非托管为 null） */
    private volatile Instant engineStartedAt;

    /** 引擎运行日志环形缓冲（时间戳 + 输出行） */
    private final List<String> engineLogs = Collections.synchronizedList(new ArrayList<>());

    /* ---------------- 运行时快照 ---------------- */

    /** 单个服务的运行时状态 */
    public record ServiceRuntime(boolean running, int port, boolean managed, String startedAt) {
    }

    /** 两个核心服务的状态快照 */
    public record ServiceSnapshot(ServiceRuntime springBoot, ServiceRuntime fastApi) {
    }

    /** 一次启动 / 重启操作的结果（含过程日志） */
    public record OperationOutcome(boolean success, String message, List<String> logs) {
    }

    /**
     * 查询两个核心服务状态。
     * Spring Boot：能响应本请求即运行中，startedAt = JVM 启动时刻（真实运行时长）；
     * AI Engine：端口监听即运行中，托管进程返回启动时刻，外部启动返回 null。
     */
    public ServiceSnapshot status() {
        boolean springRunning = isPortListening(SERVER_PORT);
        boolean engineRunning = isPortListening(ENGINE_PORT);
        Instant startedAt = engineStartedAt;
        String springStartedAt = springRunning
                ? Instant.ofEpochMilli(ManagementFactory.getRuntimeMXBean().getStartTime()).toString()
                : null;
        return new ServiceSnapshot(
                new ServiceRuntime(springRunning, SERVER_PORT, false, springStartedAt),
                new ServiceRuntime(engineRunning, ENGINE_PORT,
                        engineRunning && managedEngineProcess != null && managedEngineProcess.isAlive(),
                        engineRunning && startedAt != null ? startedAt.toString() : null));
    }

    /**
     * AI Engine 托管进程运行日志快照（uvicorn 输出，含时间戳，最多尾部 100 行）。
     * 供前端在启动 / 重启完成后拉取，实现「实时日志」展示。
     */
    public List<String> engineLogsSnapshot() {
        synchronized (engineLogs) {
            int from = Math.max(0, engineLogs.size() - 100);
            return new ArrayList<>(engineLogs.subList(from, engineLogs.size()));
        }
    }

    /* ---------------- Spring Boot Backend ---------------- */

    /**
     * 启动 Spring Boot（幂等）：已监听 8080 则直接返回成功提示。
     * 正常请求可达时本分支必然命中；「未监听则拉起进程」保留为部署完整性支持。
     */
    public OperationOutcome startSpringBoot() {
        List<String> logs = new ArrayList<>();
        addLog(logs, "开始检测 Spring Boot 服务状态 ...");
        if (isPortListening(SERVER_PORT)) {
            addLog(logs, "Spring Boot Backend (8080) 端口正常，服务已运行，无需重复启动");
            return new OperationOutcome(true, "Spring Boot 服务已在运行中", logs);
        }

        addLog(logs, "未检测到 8080 端口监听，正在启动 Spring Boot ...");
        try {
            // 开发环境：通过 Maven Wrapper 拉起；生产环境可替换为 java -jar
            Path serverRoot = Paths.get("").toAbsolutePath().normalize();
            ProcessBuilder pb = new ProcessBuilder("cmd", "/c", "mvnw.cmd", "spring-boot:run");
            pb.directory(serverRoot.toFile());
            pb.redirectErrorStream(true);
            Process process = pb.start();
            drainProcessOutput(process, logs, false);
            if (waitPortReady(SERVER_PORT, logs, "Spring Boot")) {
                addLog(logs, "Spring Boot Backend 启动成功！运行端口: " + SERVER_PORT);
                return new OperationOutcome(true, "Spring Boot 服务启动成功", logs);
            }
            addLog(logs, "Spring Boot 启动超时（30s），请查看下方日志排查");
            return new OperationOutcome(false, "Spring Boot 启动超时", logs);
        } catch (IOException e) {
            log.error("启动 Spring Boot 失败", e);
            addLog(logs, "启动失败: " + e.getMessage());
            return new OperationOutcome(false, "启动失败: " + e.getMessage(), logs);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return new OperationOutcome(false, "启动被中断", logs);
        }
    }

    /**
     * 重启 Spring Boot：运行中不支持自我终止（会切断页面所有请求），
     * 返回引导提示；未监听时走启动流程。
     */
    public OperationOutcome restartSpringBoot() {
        List<String> logs = new ArrayList<>();
        addLog(logs, "开始检测 Spring Boot 服务状态 ...");
        if (isPortListening(SERVER_PORT)) {
            addLog(logs, "Spring Boot Backend (8080) 正在运行中");
            addLog(logs, "后端服务无法在运行期间自我重启（会中断当前页面请求），请通过部署脚本手动重启");
            return new OperationOutcome(true,
                    "Spring Boot 正在运行中，自我重启需通过部署脚本手动操作", logs);
        }
        addLog(logs, "Spring Boot 未运行，转入手动启动流程 ...");
        return startSpringBoot();
    }

    /* ---------------- AI Engine (FastAPI) ---------------- */

    /**
     * 启动 AI Engine（幂等）：已监听 8000 则直接返回；否则托管启动 uvicorn
     * 并轮询等待端口就绪（最长 30s）。
     */
    public OperationOutcome startFastApi() {
        List<String> logs = new ArrayList<>();
        addLog(logs, "开始检测 FastAPI 服务状态 ...");
        if (isPortListening(ENGINE_PORT)) {
            addLog(logs, "FastAPI (8000) 端口已监听，服务已运行，无需重复启动");
            return new OperationOutcome(true, "FastAPI 服务已在运行中", logs);
        }

        Path workdir = Paths.get(engineWorkdir).toAbsolutePath().normalize();
        Path python = workdir.resolve(enginePython);
        if (!java.nio.file.Files.isRegularFile(python)) {
            addLog(logs, "未找到 Python 解释器: " + python);
            addLog(logs, "请确认 code-defect-engine/.venv 虚拟环境已创建（.venv/Scripts/python.exe）");
            return new OperationOutcome(false, "未找到 Python 解释器，无法启动 AI Engine", logs);
        }

        addLog(logs, "正在启动 FastAPI 服务 ...");
        try {
            ProcessBuilder pb = new ProcessBuilder(
                    python.toString(), "-m", "uvicorn", "main:app",
                    "--host", "127.0.0.1", "--port", String.valueOf(ENGINE_PORT));
            pb.directory(workdir.toFile());
            pb.redirectErrorStream(true);
            Process process = pb.start();
            managedEngineProcess = process;
            engineStartedAt = Instant.now();
            drainProcessOutput(process, logs, true);

            if (waitPortReady(ENGINE_PORT, logs, "FastAPI")) {
                addLog(logs, "FastAPI 服务启动成功！运行端口: " + ENGINE_PORT);
                return new OperationOutcome(true, "FastAPI 服务启动成功", logs);
            }
            if (!process.isAlive()) {
                addLog(logs, "FastAPI 进程启动后立即退出，请查看日志定位原因（如端口被占用、依赖缺失）");
                return new OperationOutcome(false, "FastAPI 进程异常退出", logs);
            }
            addLog(logs, "FastAPI 启动超时（30s），进程仍在后台运行，可稍后点击「检测状态」确认");
            return new OperationOutcome(false, "FastAPI 启动超时", logs);
        } catch (IOException e) {
            log.error("启动 FastAPI 失败", e);
            managedEngineProcess = null;
            engineStartedAt = null;
            addLog(logs, "启动失败: " + e.getMessage());
            return new OperationOutcome(false, "启动失败: " + e.getMessage(), logs);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return new OperationOutcome(false, "启动被中断", logs);
        }
    }

    /**
     * 停止服务（页面「停止服务」按钮）。
     * Spring Boot：延迟 2 秒优雅自我退出——停止响应先返回给前端，当前请求不受影响；
     *   退出后无法由页面远程拉起，需通过部署脚本（start-dev.ps1）重新启动；
     * AI Engine：托管进程 destroy / 非托管进程按端口定位 PID 后 taskkill。
     */
    public OperationOutcome stopService(String key) {
        List<String> logs = new ArrayList<>();
        if ("spring-boot".equals(key)) {
            addLog(logs, "开始检测 Spring Boot 服务状态 ...");
            if (!isPortListening(SERVER_PORT)) {
                addLog(logs, "Spring Boot 未运行，无需停止");
                return new OperationOutcome(true, "Spring Boot 服务未在运行", logs);
            }
            addLog(logs, "Spring Boot Backend (8080) 正在运行中，已接受停止指令 ...");
            scheduleSelfShutdown();
            addLog(logs, "Spring Boot 将在 2 秒后优雅退出，退出后请通过部署脚本（start-dev.ps1）重新启动");
            return new OperationOutcome(true, "Spring Boot 将在 2 秒后自动退出", logs);
        }
        if ("fast-api".equals(key)) {
            addLog(logs, "开始检测 FastAPI 服务状态 ...");
            if (!isPortListening(ENGINE_PORT)) {
                addLog(logs, "FastAPI 未运行，无需停止");
                managedEngineProcess = null;
                engineStartedAt = null;
                return new OperationOutcome(true, "FastAPI 服务未在运行", logs);
            }
            addLog(logs, "FastAPI (8000) 正在运行，准备停止 ...");
            String stopResult = stopFastApi(logs);
            if (stopResult != null) {
                return new OperationOutcome(false, stopResult, logs);
            }
            return new OperationOutcome(true, "FastAPI 服务已停止", logs);
        }
        return new OperationOutcome(false, "未知服务类型: " + key, logs);
    }

    /**
     * 延迟优雅自我退出：先让停止响应返回给前端，2 秒后关闭 Spring 上下文并退出 JVM。
     * spring-boot:run 的子进程随主线程结束而退出；System.exit 兜底防止残留非守护线程挂住 JVM。
     */
    private void scheduleSelfShutdown() {
        CompletableFuture.delayedExecutor(2, TimeUnit.SECONDS).execute(() -> {
            log.warn("收到管理页面停止指令，Spring Boot 开始优雅退出 ...");
            try {
                int exitCode = SpringApplication.exit(applicationContext);
                System.exit(exitCode);
            } catch (Exception ex) {
                log.error("优雅退出失败，强制退出", ex);
                System.exit(0);
            }
        });
    }

    /**
     * 重启 AI Engine：先停止（托管进程 destroy；非托管进程按端口定位 PID 后 taskkill），
     * 等端口释放后重新启动。
     */
    public OperationOutcome restartFastApi() {
        List<String> logs = new ArrayList<>();
        addLog(logs, "开始检测 FastAPI 服务状态 ...");
        if (isPortListening(ENGINE_PORT)) {
            addLog(logs, "FastAPI (8000) 正在运行，准备重启 ...");
            String stopResult = stopFastApi(logs);
            if (stopResult != null) {
                return new OperationOutcome(false, stopResult, logs);
            }
        } else {
            addLog(logs, "FastAPI 未运行，直接执行启动 ...");
        }
        OperationOutcome startOutcome = startFastApi();
        List<String> merged = new ArrayList<>(logs);
        for (String line : startOutcome.logs()) {
            if (!merged.contains(line)) {
                merged.add(line);
            }
        }
        return new OperationOutcome(startOutcome.success(), startOutcome.message(),
                Collections.unmodifiableList(merged));
    }

    /**
     * 停止 AI Engine：托管进程直接 destroy；非托管进程通过 netstat 定位 LISTENING PID 后 taskkill。
     *
     * @return null 表示停止成功（或本就未运行）；否则返回错误描述
     */
    private String stopFastApi(List<String> logs) {
        Process managed = managedEngineProcess;
        try {
            if (managed != null && managed.isAlive()) {
                addLog(logs, "停止页面托管启动的 FastAPI 进程 ...");
                managed.destroy();
                if (!managed.waitFor(5, java.util.concurrent.TimeUnit.SECONDS)) {
                    managed.destroyForcibly();
                    managed.waitFor(3, java.util.concurrent.TimeUnit.SECONDS);
                }
            } else {
                addLog(logs, "FastAPI 为外部启动进程，正在按端口定位并停止 ...");
                for (long pid : findPidsListeningOnPort(ENGINE_PORT)) {
                    addLog(logs, "taskkill 停止进程 PID=" + pid);
                    Process kill = new ProcessBuilder("cmd", "/c", "taskkill", "/F", "/PID",
                            String.valueOf(pid)).start();
                    kill.waitFor(5, java.util.concurrent.TimeUnit.SECONDS);
                }
            }
            // 等待端口释放
            for (int i = 0; i < STOP_WAIT_MAX_RETRY && isPortListening(ENGINE_PORT); i++) {
                Thread.sleep(STOP_WAIT_INTERVAL_MS);
            }
            if (isPortListening(ENGINE_PORT)) {
                addLog(logs, "8000 端口仍被占用（可能被非本项目进程持有），请手动处理后重试");
                return "8000 端口释放超时，重启中止";
            }
            managedEngineProcess = null;
            engineStartedAt = null;
            addLog(logs, "FastAPI 已停止，端口 8000 已释放");
            return null;
        } catch (IOException e) {
            log.error("停止 FastAPI 失败", e);
            addLog(logs, "停止失败: " + e.getMessage());
            return "停止 FastAPI 失败: " + e.getMessage();
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return "停止操作被中断";
        }
    }

    /* ---------------- 底层工具 ---------------- */

    /**
     * 端口是否被监听：ServerSocket 试绑定 127.0.0.1:port，
     * 绑定失败即认为已有进程监听（跨平台，无需外部命令）。
     */
    private boolean isPortListening(int port) {
        try (ServerSocket socket = new ServerSocket()) {
            socket.bind(new InetSocketAddress("127.0.0.1", port));
            return false;
        } catch (IOException e) {
            return true;
        }
    }

    /** 轮询等待端口就绪（最长 30s），每 5s 输出一条等待日志 */
    private boolean waitPortReady(int port, List<String> logs, String serviceName)
            throws InterruptedException {
        for (int i = 0; i < START_WAIT_MAX_RETRY; i++) {
            if (isPortListening(port)) {
                return true;
            }
            if (i > 0 && i % 10 == 0) {
                addLog(logs, serviceName + " 仍在启动中，请稍候 ...");
            }
            Thread.sleep(START_WAIT_INTERVAL_MS);
        }
        return false;
    }

    /** 守护线程异步读取子进程输出：追加到日志缓冲，防止管道缓冲写满阻塞子进程 */
    private void drainProcessOutput(Process process, List<String> logs, boolean intoEngineBuffer) {
        Thread reader = new Thread(() -> {
            try (BufferedReader br = new BufferedReader(new InputStreamReader(
                    process.getInputStream(), StandardCharsets.UTF_8))) {
                String line;
                while ((line = br.readLine()) != null) {
                    if (intoEngineBuffer) {
                        appendEngineLog(line);
                    } else if (logs.size() < LOG_BUFFER_MAX_LINES) {
                        addLog(logs, line);
                    }
                }
            } catch (IOException ignored) {
                // 进程结束 / 流关闭时的读取异常无需处理
            }
        }, "service-launcher-log-reader");
        reader.setDaemon(true);
        reader.start();
    }

    /** 通过 netstat -ano 定位监听指定端口的进程 PID（Windows） */
    private List<Long> findPidsListeningOnPort(int port) throws IOException {
        List<Long> pids = new ArrayList<>();
        String suffix = ":" + port;
        Process p = new ProcessBuilder("cmd", "/c", "netstat", "-ano", "-p", "tcp").start();
        try (BufferedReader br = new BufferedReader(new InputStreamReader(
                p.getInputStream(), "GBK"))) {
            String line;
            while ((line = br.readLine()) != null) {
                String[] parts = line.trim().split("\\s+");
                // 形如：TCP  0.0.0.0:8000  0.0.0.0:0  LISTENING  12345
                if (parts.length >= 5
                        && "TCP".equalsIgnoreCase(parts[0])
                        && parts[1].toLowerCase(Locale.ROOT).endsWith(suffix)
                        && "LISTENING".equalsIgnoreCase(parts[3])) {
                    try {
                        pids.add(Long.parseLong(parts[4]));
                    } catch (NumberFormatException ignored) {
                        // 非数字列（表头等）跳过
                    }
                }
            }
        }
        return pids;
    }

    /** 追加带时间戳的日志行到结果列表 */
    private void addLog(List<String> logs, String message) {
        logs.add(LOG_TIME_FORMAT.format(LocalTime.now()) + "  " + message);
    }

    /** 追加引擎托管日志到环形缓冲（含时间戳，超限淘汰最旧行） */
    private void appendEngineLog(String line) {
        synchronized (engineLogs) {
            engineLogs.add(LOG_TIME_FORMAT.format(LocalTime.now()) + "  " + line);
            while (engineLogs.size() > LOG_BUFFER_MAX_LINES) {
                engineLogs.remove(0);
            }
        }
    }
}
