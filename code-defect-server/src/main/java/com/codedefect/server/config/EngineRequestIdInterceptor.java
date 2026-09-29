package com.codedefect.server.config;

import java.io.IOException;
import java.util.UUID;

import org.springframework.http.HttpRequest;
import org.springframework.http.client.ClientHttpRequestExecution;
import org.springframework.http.client.ClientHttpRequestInterceptor;
import org.springframework.http.client.ClientHttpResponse;
import org.springframework.stereotype.Component;
import org.springframework.web.context.request.RequestContextHolder;
import org.springframework.web.context.request.ServletRequestAttributes;

/**
 * Server → Engine 调用链请求关联拦截器：
 * 在真正发起 HTTP 的时刻（而非 RestClient 构造期）读取当前入站请求的
 * X-Request-Id 并透传给 Engine；非请求线程（定时任务等）无入站请求时生成临时 id。
 */
@Component
public class EngineRequestIdInterceptor implements ClientHttpRequestInterceptor {

    @Override
    public ClientHttpResponse intercept(HttpRequest request,
                                        byte[] body,
                                        ClientHttpRequestExecution execution) throws IOException {
        String requestId = currentInboundRequestId();
        if (requestId == null) {
            requestId = UUID.randomUUID().toString().replace("-", "");
        }
        request.getHeaders().add(RequestIdFilter.HEADER_NAME, requestId);
        return execution.execute(request, body);
    }

    private String currentInboundRequestId() {
        if (RequestContextHolder.getRequestAttributes() instanceof ServletRequestAttributes attrs) {
            Object value = attrs.getRequest().getAttribute(RequestIdFilter.ATTRIBUTE_NAME);
            if (value instanceof String s && !s.isBlank()) {
                return s;
            }
        }
        return null;
    }
}
