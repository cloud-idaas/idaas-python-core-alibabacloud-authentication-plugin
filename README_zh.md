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
  - cloud-idaas-core >= 0.0.7b0
  - alibabacloud_eiam20211201 >= 2.13.2

## 安装

```bash
pip install cloud-idaas-core-alibabacloud-authentication-plugin
```

## 快速开始

### 1. 配置文件

配置 [阿里云凭据 SDK](https://github.com/aliyun/credentials-python) 的默认凭据链，使用有权调用 EIAM `GenerateOauthToken` 的身份。

在 `~/.cloud_idaas/client-config.json` 创建配置文件，并将示例中的应用、地域和权限换成实际配置。

```json
{
    "idaasInstanceId": "your-idaas-instance-id",
    "clientId": "your-client-id",
    "scope": "api.example.com|read:file",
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
print(f"已获取访问令牌 {bool(access_token)}")
```

## 配置详情

| 配置项 | 必填 | 说明 |
| --- | --- | --- |
| `idaasInstanceId` | 是 | IDaaS 实例 ID。 |
| `clientId` | 是 | IDaaS 应用 ID。 |
| `scope` | 是 | 格式为 `audience\|scope`。可用空格分隔同一受众下的多个权限。 |
| `openApiEndpoint` | 是 | 阿里云 EIAM OpenAPI 主机名。 |
| `authnConfiguration` | 是 | 使用 `CLIENT` 身份和 `PLUGIN` 认证方式。插件名为 `alibabacloudPluginCredentialProvider`。 |
| `httpConfiguration` | 否 | `connectTimeout` 和 `readTimeout` 的单位为毫秒，默认分别为 5000 和 10000。 |

`PLUGIN` 模式通过 EIAM OpenAPI 获取令牌，可以省略 `issuer` 和 `tokenEndpoint`。排障时可记录异常中可用的 `error_code`、`request_id` 和 `status_code`。

## 支持与反馈

- **邮箱**: cloudidaas@list.alibaba-inc.com
- **Issues**: 如有问题或建议，请提交 Issue

## 维护者

GitHub 和 PyPI 的发布步骤见[发布说明](RELEASING.md)。

## 许可证

本项目采用 [Apache License 2.0](LICENSE) 许可证。
