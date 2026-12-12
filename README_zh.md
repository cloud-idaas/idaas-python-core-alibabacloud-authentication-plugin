# cloud-idaas-core-alibabacloud-authentication-plugin

简体中文 | [English][readme-en]

[![Python Version](https://img.shields.io/badge/python-3.9%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-Apache%202.0-green.svg)][license]
[![Development Status](https://img.shields.io/badge/status-Beta-orange)](https://pypi.org/project/cloud-idaas-core-alibabacloud-authentication-plugin/)

IDaaS (Identity as a Service) 核心 SDK 的认证插件，为机器对机器认证提供阿里云 EIAM 集成能力。

## 特性

- **阿里云 EIAM 集成**: 无缝集成阿里云 EIAM 服务，实现 OAuth2 令牌生成
- **插件架构**: 实现 `cloud-idaas-core` 的 `PluginCredentialProvider` 接口
- **自动注册**: 通过 entry points 配置自动注册为插件

## 环境要求

- Python >= 3.9
- 依赖项:
  - cloud-idaas-core >= 0.0.9b0
  - alibabacloud_eiam20211201 >= 2.17.3

此版本配套 Core `0.0.9b0` 时，符合条件的 `Retry-After` 会作为内部重试信息传给 Core，由凭据刷新策略处理。

## 安装

本文适用于插件 `0.0.4b0`。从当前源码安装时，在仓库根目录执行以下命令。

```bash
python -m pip install .
```

如需使用[已发布版本][pypi]，可从 PyPI 安装。

```bash
python -m pip install cloud-idaas-core-alibabacloud-authentication-plugin
```

## 快速开始

### 1. 配置文件

配置 [阿里云凭据 SDK](https://github.com/aliyun/credentials-python) 的默认凭据链。凭据链取得的 RAM 身份需要对目标 IDaaS 应用拥有 `eiam:GenerateOauthToken` 权限。具体操作见 [RAM 权限配置][ram-permissions]。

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

# 加载配置并获取默认 scope 的首个令牌。
IDaaSCredentialProviderFactory.init()

# 获取凭证提供者
credential_provider = IDaaSCredentialProviderFactory.get_idaas_credential_provider()

# 获取访问令牌
access_token = credential_provider.get_bearer_token()
print(f"已获取访问令牌 {bool(access_token)}")
```

安装插件并创建配置文件后，也可以在仓库根目录执行 `python samples/plugin_sample.py` 运行[独立示例][sample]。示例只获取一次令牌，成功时输出 `Access token obtained True`。

## 配置详情

| 配置项 | 必填 | 说明 |
| --- | --- | --- |
| `idaasInstanceId` | 是 | IDaaS 实例 ID。 |
| `clientId` | 是 | IDaaS 应用 ID。 |
| `scope` | 是 | 填写已授予目标应用的 `受众标识\|权限标识`。多个权限用空格分隔，须属于同一受众。 |
| `openApiEndpoint` | 是 | 阿里云 EIAM OpenAPI 主机名。 |
| `authnConfiguration` | 是 | 使用 `CLIENT` 身份和 `PLUGIN` 认证方式。插件名为 `alibabacloudPluginCredentialProvider`。 |
| `httpConfiguration` | 否 | `connectTimeout` 和 `readTimeout` 的单位为毫秒，默认分别为 5000 和 10000。 |

`PLUGIN` 模式通过 EIAM OpenAPI 获取令牌，可以省略 `issuer` 和 `tokenEndpoint`。

EIAM 令牌请求支持三种代理配置。将 `httpConfiguration.useHttpsProxy` 设为 `true` 并填写 `httpsProxy`，使用指定代理。将 `useHttpsProxy` 设为 `false`，直接连接。省略这两个字段时，插件沿用 Core 的环境变量配置，可通过 `IDAAS_USE_HTTPS_PROXY=true` 启用代理，并在 `HTTPS_PROXY` 中填写代理地址。

若 `init()` 在获取首个令牌时失败，请检查 RAM 权限、应用 scope 和对应地域的端点。EIAM 返回错误时，可从 `CacheException` 记录已有的 `error_code`、`request_id` 和 `status_code`。

## 支持与反馈

- **邮箱**: cloudidaas@list.alibaba-inc.com
- **Issues**: 如有问题或建议，请提交 Issue

## 维护者

GitHub 和 PyPI 的发布步骤见[发布说明][releasing]。

## 许可证

本项目采用 [Apache License 2.0][license] 许可证。

[readme-en]: https://github.com/cloud-idaas/idaas-python-core-alibabacloud-authentication-plugin/blob/main/README.md
[license]: https://github.com/cloud-idaas/idaas-python-core-alibabacloud-authentication-plugin/blob/main/LICENSE
[pypi]: https://pypi.org/project/cloud-idaas-core-alibabacloud-authentication-plugin/#history
[ram-permissions]: https://help.aliyun.com/zh/idaas/eiam/developer-reference/alibaba-cloud-openapi-authentication
[sample]: https://github.com/cloud-idaas/idaas-python-core-alibabacloud-authentication-plugin/blob/main/samples/plugin_sample.py
[releasing]: https://github.com/cloud-idaas/idaas-python-core-alibabacloud-authentication-plugin/blob/main/RELEASING.md
