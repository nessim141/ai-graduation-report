class AzureIntegrationError(RuntimeError):
    status_code = 502

    def __init__(self, integration: str, message: str):
        super().__init__(message)
        self.integration = integration
