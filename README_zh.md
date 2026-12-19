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
  - cloud-idaas-core >= 0.0.10b0
  - alibabacloud_eiam20211201 >= 2.17.3

## 升级到 0.0.5b0

请搭配 `cloud-idaas-core>=0.0.10b0`。EIAM 的 `error_code` 可能从 `HTTP_503` 等兜底值变为 `service_unavailable` 等合法错误码。判断 HTTP 状态请使用 `status_code` 或异常类型（4xx 为 `ClientException`，5xx 为 `ServerException`）。POP 返回 HTTP 200、顶层 `code=401` 且无令牌载荷时，按 401 客户端错误处理。

从 `cloud_idaas.core` 导入 `classify_error`，传入捕获的异常即可查看 `kind`、`is_throttling`、`is_retryable` 和可用的 `request_id`。请求 ID 可来自响应体或 `X-IDaaS-Request-Id` 等响应头。例如，HTTP 400 的 `Throttling.User` 归为限流。

调用 `IDaaSCredentialProviderFactory.init()` 时，Core 仅在预热默认 Scope 遇到限流或瞬态失败时重试，最多 3 次。有效的 `Retry-After` 可将单次等待延长到 5 秒，超过 5 秒就停止重试。请为启动探针预留网络耗时及退避时间。插件不叠加重试。普通续期失败保留未过期且可用的令牌。进入 `stale` 后，刷新失败或冷却期间默认的 `LENIENT` 可以回退，设置 `failureMode=STRICT` 可改为报错。

### Tea OpenAPI 兼容性

EIAM 最终请求中只有一个 `User-Agent`，与签名前选定的值一致。合法的单次请求头优先于 `userAgent` 配置，最后使用以 `idaas-python-core-alibabacloud-authentication-plugin/<version>` 开头的默认值。自定义值须为可打印 ASCII，最长 512 字节，非法时安全回退。传输层不附加 `AlibabaCloud` 或 `TeaDSL` 包装，忽略 `ALIBABA_CLOUD_USER_AGENT`。每次请求分别处理，保留 ACS3 签名，不影响其他客户端或共享 Core 取票。

无需锁版、降级或收窄依赖范围。兼容测试分别覆盖 `alibabacloud-tea-openapi` 0.4.8、0.4.9。独立的 `latest` 测试位于集成测试仓库 `idaas-sdk-integration-tests/harness/tea_latest.py`。每次运行时按当前 Python 环境和既有依赖范围解析可安装的最新稳定版，记录实际加载的版本，即使与固定版本相同也重复执行相同检查。

## 安装

本文适用于插件 `0.0.5b0`。从当前源码安装时，在仓库根目录执行以下命令。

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
