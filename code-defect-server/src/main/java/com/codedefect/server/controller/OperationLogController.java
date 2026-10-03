package com.codedefect.server.controller;

import com.codedefect.server.common.PageResult;
import com.codedefect.server.common.Result;
import com.codedefect.server.service.OperationLogService;
import com.codedefect.server.service.impl.OperationLogServiceImpl;
import com.codedefect.server.vo.OperationLogVO;
import jakarta.servlet.http.HttpServletResponse;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.format.annotation.DateTimeFormat;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.io.IOException;
import java.io.OutputStream;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.Arrays;
import java.util.List;

/**
 * 操作审计日志接口（/api/operation-logs/**，登录即可访问，数据范围在 Service 层收口）：
 * GET /api/operation-logs          条件分页查询（ADMIN 全部；USER 仅本人，username 参数被忽略）
 * GET /api/operation-logs/export   按当前筛选条件导出 CSV（UTF-8 BOM，Excel 直开；范围同上）
 */
@Slf4j
@RestController
@RequestMapping("/api/operation-logs")
@RequiredArgsConstructor
public class OperationLogController {

    private static final DateTimeFormatter FILE_TIME = DateTimeFormatter.ofPattern("yyyyMMddHHmmss");
    private static final DateTimeFormatter CELL_TIME = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss");

    private final OperationLogService operationLogService;

    @GetMapping
    public Result<PageResult<OperationLogVO>> page(
            @RequestParam(required = false, defaultValue = "1") Long page,
            @RequestParam(required = false, defaultValue = "10") Long size,
            @RequestParam(required = false) String username,
            @RequestParam(required = false) String operation,
            @RequestParam(required = false) String module,
            @RequestParam(required = false) String resultStatus,
            @RequestParam(required = false) Long projectId,
            @RequestParam(required = false) @DateTimeFormat(pattern = "yyyy-MM-dd HH:mm:ss") LocalDateTime startTime,
            @RequestParam(required = false) @DateTimeFormat(pattern = "yyyy-MM-dd HH:mm:ss") LocalDateTime endTime) {
        return Result.success(operationLogService.page(page, size, username, operation, module,
                resultStatus, projectId, startTime, endTime));
    }

    @GetMapping("/export")
    public void export(
            @RequestParam(required = false) String username,
            @RequestParam(required = false) String operation,
            @RequestParam(required = false) String module,
            @RequestParam(required = false) String resultStatus,
            @RequestParam(required = false) Long projectId,
            @RequestParam(required = false) @DateTimeFormat(pattern = "yyyy-MM-dd HH:mm:ss") LocalDateTime startTime,
            @RequestParam(required = false) @DateTimeFormat(pattern = "yyyy-MM-dd HH:mm:ss") LocalDateTime endTime,
            HttpServletResponse response) throws IOException {
        List<OperationLogVO> rows = operationLogService.listForExport(username, operation, module,
                resultStatus, projectId, startTime, endTime, OperationLogServiceImpl.EXPORT_MAX_ROWS);

        String filename = URLEncoder.encode("操作日志_" + LocalDateTime.now().format(FILE_TIME) + ".csv",
                StandardCharsets.UTF_8).replace("+", "%20");
        response.setContentType("text/csv; charset=UTF-8");
        response.setHeader("Content-Disposition", "attachment; filename*=UTF-8''" + filename);

        OutputStream out = response.getOutputStream();
        // UTF-8 BOM：保证 Excel 直接打开中文不乱码
        out.write(new byte[]{(byte) 0xEF, (byte) 0xBB, (byte) 0xBF});
        out.write(String.join(",",
                "操作时间", "操作人", "用户ID", "业务模块", "操作类型", "关联项目ID", "业务ID",
                "请求方法", "请求URI", "结果", "耗时(ms)", "操作IP", "请求参数", "错误信息")
                .getBytes(StandardCharsets.UTF_8));
        out.write('\n');
        for (OperationLogVO row : rows) {
            String[] cells = {
                    row.getOperationTime() == null ? "" : row.getOperationTime().format(CELL_TIME),
                    row.getUsername(),
                    row.getUserId() == null ? "" : String.valueOf(row.getUserId()),
                    row.getModule(),
                    row.getOperation(),
                    row.getProjectId() == null ? "" : String.valueOf(row.getProjectId()),
                    row.getBizId(),
                    row.getRequestMethod(),
                    row.getRequestUri(),
                    row.getResultStatus(),
                    row.getCostMs() == null ? "" : String.valueOf(row.getCostMs()),
                    row.getIp(),
                    row.getRequestParams(),
                    row.getErrorMsg()
            };
            out.write(toCsvLine(cells).getBytes(StandardCharsets.UTF_8));
            out.write('\n');
        }
        out.flush();
    }

    /** RFC 4180：含逗号/引号/换行的字段用双引号包裹，内部双引号转义为两个 */
    private String toCsvLine(String[] cells) {
        return String.join(",", Arrays.stream(cells).map(this::escapeCsv).toList());
    }

    private String escapeCsv(String raw) {
        if (raw == null) {
            return "";
        }
        String value = raw.replace("\r", " ").replace("\n", "\\n");
        // CSV 公式注入中和：首字符（忽略前导空白/制表符）为 = + - @ 时前置单引号，
        // 强制 Excel/WPS 按文本解析，防止单元格被当作公式执行（=cmd|... / +1+1 等）
        String stripped = value.stripLeading();
        if (!stripped.isEmpty() && "=+-@".indexOf(stripped.charAt(0)) >= 0) {
            value = "'" + value;
        }
        if (value.contains(",") || value.contains("\"")) {
            value = "\"" + value.replace("\"", "\"\"") + "\"";
        }
        return value;
    }
}
