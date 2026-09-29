package com.codedefect.server.common;

import com.baomidou.mybatisplus.core.metadata.IPage;
import lombok.Data;

import java.io.Serializable;
import java.util.Collections;
import java.util.List;

/**
 * 统一分页返回结构
 *
 * @param <T> 列表元素类型
 */
@Data
public class PageResult<T> implements Serializable {

    /** 当前页码，从 1 开始 */
    private Long page;

    /** 每页条数 */
    private Long size;

    /** 总记录数 */
    private Long total;

    /** 总页数 */
    private Long pages;

    /** 当前页数据 */
    private List<T> records;

    public PageResult() {
    }

    public PageResult(Long page, Long size, Long total, Long pages, List<T> records) {
        this.page = page;
        this.size = size;
        this.total = total;
        this.pages = pages;
        this.records = records;
    }

    /**
     * 基于 MyBatis-Plus 的 IPage 构建分页结果。
     */
    public static <T> PageResult<T> of(IPage<T> page) {
        List<T> records = page.getRecords() == null ? Collections.emptyList() : page.getRecords();
        return new PageResult<>(page.getCurrent(), page.getSize(), page.getTotal(), page.getPages(), records);
    }

    /**
     * 空分页（数据范围外无可见数据时直接返回，避免无意义查库）。
     */
    public static <T> PageResult<T> empty() {
        return new PageResult<>(1L, 10L, 0L, 0L, Collections.emptyList());
    }
}
