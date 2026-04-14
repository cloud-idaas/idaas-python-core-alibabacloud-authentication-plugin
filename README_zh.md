# cloud-idaas-core-alibabacloud-authentication-plugin

简体中文 | [English](README.md)

[![Python Version](https://img.shields.io/badge/python-3.9%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-Apache%202.0-green.svg)](LICENSE)
[![Development Status](https://img.shields.io/badge/status-Beta-orange)](https://pypi.org/project/cloud-idaas-core-alibabacloud-authentication-plugin/)

IDaaS (Identity as a Service) 核心 SDK 的认证插件，为机器对机器认证提供阿里云 EIAM 集成能力。

## 特性

- **阿里云 EIAM 集成**: 无缝集成阿里云 EIAM 服务，实现 OAuth2 令牌生成
- **插件架构**: 实现 `cloud-idaas-core` 的 `PluginCredentialProvider` 接口
- **自动注册**: 通过 entry points 配置自动注册为插件

## 环境要求

- Python >= 3.9
- 依赖项:
  - cloud-idaas-core >= 0.0.2b0
  - alibabacloud_eiam20211201 >= 2.13.2

## 安装

```bash
pip install cloud-idaas-core-alibabacloud-authentication-plugin
```

## 快速开始

### 1. 配置文件

创建配置文件 `~/.cloud_idaas/client_config.json`:

```json
{
    "idaasInstanceId": "your-idaas-instance-id",
    "clientId": "your-client-id",
    "issuer": "your-idaas-issuer-url",
    "tokenEndpoint": "your-idaas-token-endpoint",
    "scope": "your-requested-scope",
    "openApiEndpoint": "eiam.[region_id].aliyuncs.com",
    "authnConfiguration": {
        "identityType": "CLIENT",
        "authnMethod": "PLUGIN",
        "pluginName": "alibabacloudPluginCredentialProvider"
    }
}
```

### 2. 在代码中使用

```python
from cloud_idaas.core import IDaaSCredentialProviderFactory

# 初始化（自动加载配置文件）
IDaaSCredentialProviderFactory.init()

# 获取凭证提供者
credential_provider = IDaaSCredentialProviderFactory.get_idaas_credential_provider()

# 获取访问令牌
access_token = credential_provider.get_bearer_token()
print(f"Access Token: {access_token}")
```

## 配置详情

### 完整配置示例

```json
{
    "idaasInstanceId": "idaas_xxx",
    "clientId": "app_xxx",
    "issuer": "https://xxx/api/v2/iauths_system/oauth2",
    "tokenEndpoint": "https://xxx/api/v2/iauths_system/oauth2/token",
    "scope": "api.example.com|read:file",
    "openApiEndpoint": "eiam.[region_id].aliyuncs.com",
    "authnConfiguration": {
        "identityType": "CLIENT",
        "authnMethod": "PLUGIN",
        "pluginName": "alibabacloudPluginCredentialProvider"
    },
    "httpConfiguration": {
        "connectTimeout": 5000,
        "readTimeout": 10000
    }
}
```

### 配置项说明

| 配置项 | 类型 | 必填 | 说明 |
|-------------------|------|----------|-------------|
| idaasInstanceId | string | 是 | IDaaS 实例 ID |
| clientId | string | 是 | 认证使用的客户端 ID |
| issuer | string | 是 | OAuth2 颁发者 URL |
| tokenEndpoint | string | 是 | OAuth2 令牌端点 URL |
| scope | string | 否 | 请求的权限范围 |
| openApiEndpoint | string | 是 | 阿里云 EIAM OpenAPI 端点 |
| authnConfiguration | object | 是 | 认证配置 |
| httpConfiguration | object | 否 | HTTP 客户端配置 |

### 插件配置

要使用此插件，需将 `authnMethod` 设置为 `PLUGIN` 并指定插件名称:

```json
{
    "authnConfiguration": {
        "identityType": "CLIENT",
        "authnMethod": "PLUGIN",
        "pluginName": "alibabacloudPluginCredentialProvider"
    }
}
```

## 支持与反馈

- **邮箱**: cloudidaas@list.alibaba-inc.com
- **Issues**: 如有问题或建议，请提交 Issue

## 许可证

本项目采用 [Apache License 2.0](LICENSE) 许可证。
