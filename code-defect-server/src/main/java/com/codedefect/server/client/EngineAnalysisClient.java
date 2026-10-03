package com.codedefect.server.client;

import java.util.Map;

import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.HttpClientErrorException;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

import lombok.extern.slf4j.Slf4j;

/**
 * Python AI 引擎（FastAPI）模型分析客户端。
 *
 * 调用只读内部接口（X-Engine-Token 鉴权）：
 *   GET /internal/analysis/confusion    阈值-混淆矩阵模拟（含 19 点曲线）
 *   GET /internal/analysis/global-shap  全局 SHAP 特征贡献汇总
 *
 * 引擎业务失败为 HTTP 200 + body.code 4xx（如 404 无样本），
 * 原样透传给前端；传输层异常按 500 处理。
 */
@Slf4j
@Component
public class EngineAnalysisClient {

    private static final String CONFUSION_PATH = "/internal/analysis/confusion";
    private static final String GLOBAL_SHAP_PATH = "/internal/analysis/global-shap";

    private final RestClient restClient;

    public EngineAnalysisClient(
            @Qualifier("engineRestClient") RestClient restClient) {
        this.restClient = restClient;
    }

    /** 阈值-混淆矩阵模拟；阈值取值 0.01..0.99，modelId 可空。 */
    public Map<String, Object> confusion(Long projectId, Long modelId, double threshold) {
        try {
            String uri = CONFUSION_PATH
                    + "?projectId={projectId}&threshold={threshold}"
                    + (modelId == null ? "" : "&modelId={modelId}");
            RestClient.RequestHeadersSpec<?> spec = restClient.get()
                    .uri(uri, modelId == null
                            ? new Object[]{projectId, round(threshold)}
                            : new Object[]{projectId, round(threshold), modelId})
                    .accept(MediaType.APPLICATION_JSON);
            DataResponse response = spec.retrieve().body(DataResponse.class);
            return unwrap(response, "混淆指标查询失败");
        } catch (EngineAnalysisException e) {
            throw e;
        } catch (HttpClientErrorException e) {
            // 引擎 4xx（如 FastAPI 422 参数校验）为请求错误，归一为 400，不误报引擎不可用
            log.warn("Engine 拒绝混淆指标请求 status={} body={}",
                    e.getStatusCode(), e.getResponseBodyAsString());
            throw new EngineAnalysisException(
                    "引擎拒绝请求（参数错误）：" + e.getResponseBodyAsString(), e, 400);
        } catch (RestClientException e) {
            log.warn("调用 Engine 混淆指标失败：{}", e.getMessage());
            throw new EngineAnalysisException("AI 引擎不可用：" + e.getMessage(), e, null);
        } catch (Exception e) {
            log.error("解析 Engine 混淆指标响应失败", e);
            throw new EngineAnalysisException("解析引擎响应失败：" + e.getMessage(), e, null);
        }
    }

    /** 全局 SHAP 汇总；topN 1..64，onlyLabeled 控制是否仅统计已标注提交。 */
    public Map<String, Object> globalShap(Long projectId, Long modelId,
                                          int topN, boolean onlyLabeled) {
        try {
            String uri = GLOBAL_SHAP_PATH
                    + "?projectId={projectId}&topN={topN}&onlyLabeled={onlyLabeled}"
                    + (modelId == null ? "" : "&modelId={modelId}");
            Object[] vars = modelId == null
                    ? new Object[]{projectId, topN, onlyLabeled}
                    : new Object[]{projectId, topN, onlyLabeled, modelId};
            DataResponse response = restClient.get()
                    .uri(uri, vars)
                    .accept(MediaType.APPLICATION_JSON)
                    .retrieve()
                    .body(DataResponse.class);
            return unwrap(response, "全局 SHAP 查询失败");
        } catch (EngineAnalysisException e) {
            throw e;
        } catch (HttpClientErrorException e) {
            // 引擎 4xx（如 topN 越界触发 FastAPI 422）为请求错误，归一为 400，不误报引擎不可用
            log.warn("Engine 拒绝全局 SHAP 请求 status={} body={}",
                    e.getStatusCode(), e.getResponseBodyAsString());
            throw new EngineAnalysisException(
                    "引擎拒绝请求（参数错误）：" + e.getResponseBodyAsString(), e, 400);
        } catch (RestClientException e) {
            log.warn("调用 Engine 全局 SHAP 失败：{}", e.getMessage());
            throw new EngineAnalysisException("AI 引擎不可用：" + e.getMessage(), e, null);
        } catch (Exception e) {
            log.error("解析 Engine 全局 SHAP 响应失败", e);
            throw new EngineAnalysisException("解析引擎响应失败：" + e.getMessage(), e, null);
        }
    }

    private static double round(double threshold) {
        return Math.round(threshold * 100.0) / 100.0;
    }

    private Map<String, Object> unwrap(DataResponse response, String fallback) {
        if (response == null) {
            throw new EngineAnalysisException("引擎响应为空", null, null);
        }
        if (!Integer.valueOf(200).equals(response.code())) {
            int code = response.code() != null
                    && (response.code() == 400 || response.code() == 404
                        || response.code() == 409)
                    ? response.code() : 400;
            String msg = response.message() != null && !response.message().isBlank()
                    ? response.message() : fallback;
            throw new EngineAnalysisException(msg, null, code);
        }
        return response.data();
    }

    /** 引擎调用失败异常；engineCode 为引擎业务状态码，传输层异常为 null。 */
    public static class EngineAnalysisException extends RuntimeException {

        private final Integer engineCode;

        public EngineAnalysisException(String message, Throwable cause, Integer engineCode) {
            super(message, cause);
            this.engineCode = engineCode;
        }

        public Integer getEngineCode() {
            return engineCode;
        }
    }

    private record DataResponse(Integer code, String message, Map<String, Object> data) {
    }
}
