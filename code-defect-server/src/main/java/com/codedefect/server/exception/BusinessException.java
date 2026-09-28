package com.codedefect.server.exception;

/**
 * 业务异常：由业务逻辑主动抛出，由全局异常处理器统一处理。
 */
public class BusinessException extends RuntimeException {

    /** 业务错误码 */
    private final Integer code;

    public BusinessException(String message) {
        super(message);
        this.code = 500;
    }

    public BusinessException(Integer code, String message) {
        super(message);
        this.code = code;
    }

    public Integer getCode() {
        return code;
    }
}
