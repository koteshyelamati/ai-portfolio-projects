# CloudFormation custom resource: returns the IAM bootstrap brokers of an MSK cluster.
# AWS::MSK::ServerlessCluster has no attribute for them, so the stack asks the Kafka API.
# Runs inline (ZipFile) in template.yaml, which is where cfnresponse comes from;
# keep the two copies identical (deploy/tests checks that they match).
import boto3
import cfnresponse


def handler(event, context):
    physical_id = event.get("PhysicalResourceId", "bootstrap-brokers")
    try:
        if event["RequestType"] == "Delete":
            cfnresponse.send(event, context, cfnresponse.SUCCESS, {}, physical_id)
            return
        arn = event["ResourceProperties"]["ClusterArn"]
        response = boto3.client("kafka").get_bootstrap_brokers(ClusterArn=arn)
        brokers = response.get("BootstrapBrokerStringSaslIam")
        if not brokers:
            raise ValueError("cluster has no IAM bootstrap brokers (is IAM auth enabled?)")
        cfnresponse.send(event, context, cfnresponse.SUCCESS, {"Brokers": brokers}, arn)
    except Exception as e:  # always answer, or the stack waits an hour for the timeout
        cfnresponse.send(event, context, cfnresponse.FAILED, {}, physical_id, reason=str(e)[:500])
