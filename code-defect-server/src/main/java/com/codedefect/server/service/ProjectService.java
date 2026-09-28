package com.codedefect.server.service;

import com.codedefect.server.common.PageResult;
import com.codedefect.server.dto.ProjectCreateDTO;
import com.codedefect.server.dto.ProjectUpdateDTO;
import com.codedefect.server.vo.ProjectVO;

/**
 * 项目管理 Service
 */
public interface ProjectService {

    /**
     * 分页查询项目。
     *
     * @param page     页码，从 1 开始
     * @param size     每页条数
     * @param keyword  项目名称/标识关键字（可空）
     * @param status   项目状态（可空）
     * @param language 开发语言（可空）
     * @return 分页结果
     */
    PageResult<ProjectVO> page(Integer page, Integer size, String keyword, String status, String language);

    /**
     * 根据 ID 查询项目详情。
     */
    ProjectVO getById(Long id);

    /**
     * 新增项目。
     *
     * @return 新项目 ID
     */
    Long create(ProjectCreateDTO dto);

    /**
     * 根据 ID 修改项目。
     */
    void update(Long id, ProjectUpdateDTO dto);

    /**
     * 根据 ID 逻辑删除项目。
     */
    void delete(Long id);
}
