"""Create the DynamoDB table for Alpha Watch stock cache.

Usage:
    python scripts/create_dynamodb_table.py

Requires AWS credentials configured (via `aws configure` or env vars).
"""

import boto3
from botocore.exceptions import ClientError
from dotenv import load_dotenv

load_dotenv()  # Load AWS_ACCESS_KEY_ID etc. from backend/.env


TABLE_NAME = "alpha-watch-stock-cache"
REGION = "us-east-1"


def create_table(dynamodb=None):
    if dynamodb is None:
        dynamodb = boto3.resource("dynamodb", region_name=REGION)

    try:
        table = dynamodb.create_table(
            TableName=TABLE_NAME,
            KeySchema=[
                {"AttributeName": "symbol", "KeyType": "HASH"},  # Partition key
            ],
            AttributeDefinitions=[
                {"AttributeName": "symbol", "AttributeType": "S"},
            ],
            BillingMode="PAY_PER_REQUEST",  # No provisioned capacity needed
        )
        print(f"Creating table {TABLE_NAME}...")
        table.wait_until_exists()
        print(f"Table {TABLE_NAME} created successfully.")
        return table
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ResourceInUseException":
            print(f"Table {TABLE_NAME} already exists.")
            return dynamodb.Table(TABLE_NAME)
        raise


if __name__ == "__main__":
    create_table()

