# cloud-idaas-core-alibabacloud-authentication-plugin

[简体中文][readme-zh] | English

[![Python Version](https://img.shields.io/badge/python-3.9%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-Apache%202.0-green.svg)][license]
[![Development Status](https://img.shields.io/badge/status-Beta-orange)](https://pypi.org/project/cloud-idaas-core-alibabacloud-authentication-plugin/)

Authentication plugin for IDaaS (Identity as a Service) core SDK, providing Alibaba Cloud EIAM integration for machine-to-machine authentication.

## Features

- **Alibaba Cloud EIAM Integration**: Seamlessly integrates with Alibaba Cloud EIAM service for OAuth2 token generation
- **Plugin Architecture**: Implements the `PluginCredentialProvider` interface from `cloud-idaas-core`
- **Automatic Registration**: Auto-registers as a plugin via entry points configuration

## Requirements

- Python >= 3.9
- Dependencies:
  - cloud-idaas-core >= 0.0.8b0
  - alibabacloud_eiam20211201 >= 2.17.3

With Core `0.0.9b0`, the plugin forwards eligible `Retry-After` hints as internal retry metadata for Core's credential refresh policy.

## Installation

This guide applies to plugin version `0.0.4b0`. To install this source checkout, run the following command from the repository root.

```bash
python -m pip install .
```

To install a [published release][pypi], use PyPI.

```bash
python -m pip install cloud-idaas-core-alibabacloud-authentication-plugin
```

## Quick Start

### 1. Configuration File

Configure the [Alibaba Cloud Credentials SDK](https://github.com/aliyun/credentials-python) default credential chain. The RAM identity it resolves needs `eiam:GenerateOauthToken` on the target IDaaS application. See the [RAM permissions guide][ram-permissions].

Create `~/.cloud_idaas/client-config.json` and replace the sample application, region, and permission with your configuration.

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

### 2. Use in code

```python
from cloud_idaas.core import IDaaSCredentialProviderFactory

# Load the configuration and fetch the first token for the default scope.
IDaaSCredentialProviderFactory.init()

# Get credential provider
credential_provider = IDaaSCredentialProviderFactory.get_idaas_credential_provider()

# Get access token
access_token = credential_provider.get_bearer_token()
print(f"Access token obtained {bool(access_token)}")
```

To run the [standalone example][sample], use `python samples/plugin_sample.py` from the repository root after installing the plugin and creating the configuration file. It obtains one token and prints `Access token obtained True` on success.

## Configuration Details

| Field | Required | Description |
| --- | --- | --- |
| `idaasInstanceId` | Yes | IDaaS instance ID. |
| `clientId` | Yes | IDaaS application ID. |
| `scope` | Yes | Use `audience\|permission` values granted to the target application. Separate permissions for the same audience with spaces. |
| `openApiEndpoint` | Yes | Alibaba Cloud EIAM OpenAPI hostname. |
| `authnConfiguration` | Yes | Use the `CLIENT` identity and `PLUGIN` method. The plugin name is `alibabacloudPluginCredentialProvider`. |
| `httpConfiguration` | No | `connectTimeout` and `readTimeout` are in milliseconds and default to 5000 and 10000. |

`PLUGIN` obtains the token through EIAM OpenAPI. You can omit `issuer` and `tokenEndpoint`.

For EIAM token requests, set `httpConfiguration.useHttpsProxy` to `true` and provide `httpsProxy` to use an explicit proxy. Set `useHttpsProxy` to `false` to connect directly. Omit both fields to use Core's environment-based proxy settings, enabled with `IDAAS_USE_HTTPS_PROXY=true` and a proxy URL in `HTTPS_PROXY`.

If `init()` fails while requesting the first token, check the RAM permission, application scope, and regional endpoint. For an EIAM error, record the available `error_code`, `request_id`, and `status_code` from the `CacheException`.

## Support and Feedback

- **Email**: cloudidaas@list.alibaba-inc.com
- **Issues**: Please submit an Issue for questions or suggestions

## Maintainers

See [Releasing][releasing] for the GitHub and PyPI release steps.

## License

This project is licensed under the [Apache License 2.0][license].

[readme-zh]: https://github.com/cloud-idaas/idaas-python-core-alibabacloud-authentication-plugin/blob/main/README_zh.md
[license]: https://github.com/cloud-idaas/idaas-python-core-alibabacloud-authentication-plugin/blob/main/LICENSE
[pypi]: https://pypi.org/project/cloud-idaas-core-alibabacloud-authentication-plugin/#history
[ram-permissions]: https://help.aliyun.com/en/idaas/eiam/developer-reference/alibaba-cloud-openapi-authentication
[sample]: https://github.com/cloud-idaas/idaas-python-core-alibabacloud-authentication-plugin/blob/main/samples/plugin_sample.py
[releasing]: https://github.com/cloud-idaas/idaas-python-core-alibabacloud-authentication-plugin/blob/main/RELEASING.md
