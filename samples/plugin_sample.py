from cloud_idaas.core import IDaaSCredentialProviderFactory


def main():
    IDaaSCredentialProviderFactory.init()
    credential_provider = IDaaSCredentialProviderFactory.get_idaas_credential_provider()
    access_token = credential_provider.get_bearer_token()
    print(f"Access token obtained {bool(access_token)}")


if __name__ == "__main__":
    main()
