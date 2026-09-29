package com.codedefect.server.exception;

/**
 * 业务异常：由业务逻辑主动抛出，由全局异常处理器统一处理。
 */
public class BusinessException extends RuntimeException {

    /** 业务错误码 */
    private final Integer code;

    /** 失败响应附带的业务数据（如 409 时携带进行中任务 id） */
    private final transient Object data;

    public BusinessException(String message) {
        super(message);
        this.code = 500;
        this.data = null;
    }

    public BusinessException(Integer code, String message) {
        super(message);
        this.code = code;
        this.data = null;
    }

    public BusinessException(Integer code, String message, Object data) {
        super(message);
        this.code = code;
        this.data = data;
    }

    public Integer getCode() {
        return code;
    }

    public Object getData() {
        return data;
    }
}
