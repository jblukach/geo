import unittest
import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from geo.geo_download import GeoDownload
from geo.geo_search_use1 import GeoSearchUSE1
from geo.geo_search_use2 import GeoSearchUSE2
from geo.geo_search_usw2 import GeoSearchUSW2
from geo.geo_stack import GeoStack


class StackTests(unittest.TestCase):

    def setUp(self):
        self.app = cdk.App()
        self.env = cdk.Environment(account="123456789012", region="us-east-2")
        self.download_stack = GeoDownload(
            self.app,
            "GeoDownload",
            env=self.env,
            synthesizer=cdk.DefaultStackSynthesizer(qualifier="lukach"),
        )
        self.search_use1 = GeoSearchUSE1(
            self.app,
            "GeoSearchUSE1",
            env=cdk.Environment(account="123456789012", region="us-east-1"),
            synthesizer=cdk.DefaultStackSynthesizer(qualifier="lukach"),
        )
        self.search_usw2 = GeoSearchUSW2(
            self.app,
            "GeoSearchUSW2",
            env=cdk.Environment(account="123456789012", region="us-west-2"),
            synthesizer=cdk.DefaultStackSynthesizer(qualifier="lukach"),
        )
        self.search_use2 = GeoSearchUSE2(
            self.app,
            "GeoSearchUSE2",
            env=cdk.Environment(account="123456789012", region="us-east-2"),
            synthesizer=cdk.DefaultStackSynthesizer(qualifier="lukach"),
        )
        self.geo_stack = GeoStack(
            self.app,
            "GeoStack",
            env=cdk.Environment(account="123456789012", region="us-east-1"),
            synthesizer=cdk.DefaultStackSynthesizer(qualifier="lukach"),
        )

        self.download_stack.add_stack_dependency(self.search_use1)
        self.download_stack.add_stack_dependency(self.search_usw2)
        self.download_stack.add_stack_dependency(self.search_use2)
        self.download_stack.add_stack_dependency(self.geo_stack)

    def test_download_stack_has_trigger_custom_resource(self):
        template = Template.from_stack(self.download_stack)
        # Custom::Trigger resource should be synthesized by TriggerFunction
        template.has_resource_properties(
            "Custom::Trigger",
            {
                "ExecuteOnHandlerChange": True,
                "InvocationType": "RequestResponse",
            },
        )
        deployment_id = next(iter(template.find_resources("Custom::CDKBucketDeployment")))
        trigger = next(iter(template.find_resources("Custom::Trigger").values()))
        self.assertIn(deployment_id, trigger["DependsOn"])

    def test_github_can_invoke_downloader(self):
        template = Template.from_stack(self.geo_stack)
        template.has_resource_properties(
            "AWS::IAM::Policy",
            {
                "PolicyDocument": {
                    "Statement": Match.array_with([
                        Match.object_like({
                            "Action": "lambda:InvokeFunction",
                            "Effect": "Allow",
                            "Resource": "arn:aws:lambda:us-east-2:123456789012:function:geodownload",
                        })
                    ])
                }
            },
        )

    def test_download_stack_has_no_requests_layer(self):
        template = Template.from_stack(self.download_stack)
        layers = template.find_resources("AWS::Lambda::LayerVersion")
        self.assertFalse(any(layer["Properties"].get("LayerName") == "requests"
                             for layer in layers.values()))
        functions = template.find_resources("AWS::Lambda::Function")
        download = next(resource for resource in functions.values()
                        if resource["Properties"].get("FunctionName") == "geodownload")
        self.assertNotIn("Layers", download["Properties"])

    def test_download_stack_dependencies(self):
        dependencies = self.download_stack.dependencies
        dep_stack_names = {dep.stack_name for dep in dependencies}
        self.assertIn("GeoSearchUSE1", dep_stack_names)
        self.assertIn("GeoSearchUSW2", dep_stack_names)
        self.assertIn("GeoSearchUSE2", dep_stack_names)
        self.assertIn("GeoStack", dep_stack_names)

    def test_search_account_invoke_permissions(self):
        for stack in (self.search_use1, self.search_use2, self.search_usw2):
            with self.subTest(region=stack.region):
                template = Template.from_stack(stack)
                parameters = template.to_json()["Parameters"]
                permissions = [
                    resource["Properties"]
                    for resource in template.find_resources("AWS::Lambda::Permission").values()
                ]
                search_id = next(
                    logical_id for logical_id, resource in
                    template.find_resources("AWS::Lambda::Function").items()
                    if resource["Properties"].get("FunctionName") == "search"
                )
                self.assertNotIn(
                    "/organization/id",
                    [parameter.get("Default") for parameter in parameters.values()],
                )
                self.assertFalse(any("PrincipalOrgID" in permission for permission in permissions))
                for name in ("/account/agent", "/account/beta"):
                    parameter_id = next(
                        logical_id for logical_id, parameter in parameters.items()
                        if parameter.get("Default") == name
                        and parameter.get("Type") == "AWS::SSM::Parameter::Value<String>"
                    )
                    self.assertIn(
                        {
                            "Action": "lambda:InvokeFunction",
                            "FunctionName": {"Fn::GetAtt": [search_id, "Arn"]},
                            "Principal": {"Ref": parameter_id},
                        },
                        permissions,
                    )
                template.has_resource_properties(
                    "AWS::Lambda::Permission",
                    {
                        "Action": "lambda:InvokeFunction",
                        "FunctionName": {"Fn::GetAtt": [search_id, "Arn"]},
                        "Principal": "apigateway.amazonaws.com",
                        "SourceAccount": {"Ref": "apiaccountParameter"},
                        "SourceArn": {
                            "Fn::Join": [
                                "",
                                [
                                    f"arn:aws:execute-api:{stack.region}:",
                                    {"Ref": "apiaccountParameter"},
                                    ":*/*/*/geo*",
                                ],
                            ]
                        },
                    },
                )


if __name__ == "__main__":
    unittest.main()
