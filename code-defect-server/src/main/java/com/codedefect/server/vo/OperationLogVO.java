package com.codedefect.server.vo;

import lombok.Data;

import java.time.LocalDateTime;

/**
 * 操作审计日志展示对象
 */
@Data
public class OperationLogVO {

    private Long id;

    private Long userId;

    private String username;

    private String operation;

    private String module;

    private Long projectId;

    private String bizId;

    private String requestMethod;

    private String requestUri;

    private String requestParams;

    private String resultStatus;

    private String errorMsg;

    private String ip;

    private String userAgent;

    private Long costMs;

    private LocalDateTime operationTime;
}
