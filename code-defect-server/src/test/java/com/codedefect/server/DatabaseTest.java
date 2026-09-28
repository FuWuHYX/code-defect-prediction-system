package com.codedefect.server;

import com.codedefect.server.entity.ModelInfo;
import com.codedefect.server.mapper.ModelInfoMapper;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

import java.util.List;
import java.util.Set;
import java.util.stream.Collectors;

import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * 数据库连接与预置数据验证测试。
 */
@SpringBootTest
class DatabaseTest {

    @Autowired
    private ModelInfoMapper modelInfoMapper;

    @Test
    void shouldQueryThreeDefaultModels() {
        List<ModelInfo> models = modelInfoMapper.selectList(null);

        Set<String> modelNames = models.stream()
                .map(ModelInfo::getModelName)
                .collect(Collectors.toSet());

        assertTrue(modelNames.contains("XGBoost JIT Baseline"),
                "缺少预置模型：XGBoost JIT Baseline");
        assertTrue(modelNames.contains("CodeBERT Semantic Model"),
                "缺少预置模型：CodeBERT Semantic Model");
        assertTrue(modelNames.contains("CodeGuard Fusion Model"),
                "缺少预置模型：CodeGuard Fusion Model");
    }
}
