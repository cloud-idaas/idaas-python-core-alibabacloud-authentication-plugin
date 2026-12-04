# cloud-idaas-core-alibabacloud-authentication-plugin

[简体中文](README_zh.md) | English

[![Python Version](https://img.shields.io/badge/python-3.9%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-Apache%202.0-green.svg)](LICENSE)
[![Development Status](https://img.shields.io/badge/status-Beta-orange)](https://pypi.org/project/cloud-idaas-core-alibabacloud-authentication-plugin/)

Authentication plugin for IDaaS (Identity as a Service) core SDK, providing Alibaba Cloud EIAM integration for machine-to-machine authentication.

## Features

- **Alibaba Cloud EIAM Integration**: Seamlessly integrates with Alibaba Cloud EIAM service for OAuth2 token generation
- **Plugin Architecture**: Implements the `PluginCredentialProvider` interface from `cloud-idaas-core`
- **Automatic Registration**: Auto-registers as a plugin via entry points configuration

## Requirements

- Python >= 3.9
- Dependencies:
  - cloud-idaas-core >= 0.0.7b0
  - alibabacloud_eiam20211201 >= 2.13.2

## Installation

```bash
pip install cloud-idaas-core-alibabacloud-authentication-plugin
```

## Quick Start

### 1. Configuration File

Configure the [Alibaba Cloud Credentials SDK](https://github.com/aliyun/credentials-python) default credential chain with an identity allowed to call EIAM `GenerateOauthToken`.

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

# Initialize (automatically loads configuration file)
IDaaSCredentialProviderFactory.init()

# Get credential provider
credential_provider = IDaaSCredentialProviderFactory.get_idaas_credential_provider()

# Get access token
access_token = credential_provider.get_bearer_token()
print(f"Access token obtained {bool(access_token)}")
```

## Configuration Details

| Field | Required | Description |
| --- | --- | --- |
| `idaasInstanceId` | Yes | IDaaS instance ID. |
| `clientId` | Yes | IDaaS application ID. |
| `scope` | Yes | Use `audience\|scope`. Separate multiple permissions for the same audience with spaces. |
| `openApiEndpoint` | Yes | Alibaba Cloud EIAM OpenAPI hostname. |
| `authnConfiguration` | Yes | Use the `CLIENT` identity and `PLUGIN` method. The plugin name is `alibabacloudPluginCredentialProvider`. |
| `httpConfiguration` | No | `connectTimeout` and `readTimeout` are in milliseconds and default to 5000 and 10000. |

`PLUGIN` obtains the token through EIAM OpenAPI. You can omit `issuer` and `tokenEndpoint`. For troubleshooting, record the available `error_code`, `request_id`, and `status_code` from the exception.

## Support and Feedback

- **Email**: cloudidaas@list.alibaba-inc.com
- **Issues**: Please submit an Issue for questions or suggestions

## Maintainers

See [Releasing](RELEASING.md) for the GitHub and PyPI release steps.

## License

This project is licensed under the [Apache License 2.0](LICENSE).