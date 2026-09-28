package com.codedefect.server;

import org.mybatis.spring.annotation.MapperScan;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
@MapperScan("com.codedefect.server.mapper")
public class CodeDefectServerApplication {

    public static void main(String[] args) {
        SpringApplication.run(CodeDefectServerApplication.class, args);
    }

}
