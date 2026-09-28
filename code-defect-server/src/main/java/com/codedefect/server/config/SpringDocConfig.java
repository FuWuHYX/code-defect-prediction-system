package com.codedefect.server.config;

import io.swagger.v3.oas.models.Components;
import io.swagger.v3.oas.models.OpenAPI;
import io.swagger.v3.oas.models.info.Info;
import io.swagger.v3.oas.models.security.SecurityRequirement;
import io.swagger.v3.oas.models.security.SecurityScheme;
import io.swagger.v3.oas.models.servers.Server;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

import java.util.List;

/**
 * OpenAPI / SpringDoc 文档元信息配置。
 *
 * 访问入口：
 * - Knife4j UI：http://localhost:8080/doc.html
 * - 原生 OpenAPI JSON：http://localhost:8080/v3/api-docs
 */
@Configuration
public class SpringDocConfig {

    /**
     * JWT Bearer 认证方案名称（在文档右上角「Authorize」中展示）。
     */
    private static final String SECURITY_SCHEME_NAME = "Bearer-JWT";

    @Bean
    public OpenAPI codeDefectOpenAPI() {
        return new OpenAPI()
                .info(new Info()
                        .title("代码变更缺陷预测及可解释分析系统 API")
                        .version("1.0.0")
                        .description("基于代码特征与大语言模型融合的代码变更缺陷预测及可解释分析系统后端接口文档"))
                .servers(List.of(
                        new Server().url("http://localhost:8080").description("本地开发环境")
                ))
                .components(new Components()
                        .addSecuritySchemes(SECURITY_SCHEME_NAME, new SecurityScheme()
                                .type(SecurityScheme.Type.HTTP)
                                .scheme("bearer")
                                .bearerFormat("JWT")
                                .in(SecurityScheme.In.HEADER)
                                .name("Authorization")))
                // 全局应用 JWT 认证要求（文档中所有接口默认携带 Bearer Token）
                .addSecurityItem(new SecurityRequirement().addList(SECURITY_SCHEME_NAME));
    }
}
