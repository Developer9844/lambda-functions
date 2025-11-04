import boto3
import time
from datetime import datetime, timedelta
import json

athena_client = boto3.client('athena')
ses_client = boto3.client('ses', region_name='us-west-2')  # Adjust region as needed

SENDER = 'Amplify API <no-reply@ifaxapp.com>'  # SES verified sender email
ATHENA_DB = 'default'
ATHENA_OUTPUT = 's3://fillhq-logs/athena-query-logs/'
ACCOUNT_ID = '686930964270'
REGION = 'us-west-2'
S3_BUCKET = 'fillhq-logs'
S3_PREFIX = 'AWSLogs'

# App Mapping for selecting domains and email based on app number
APP_MAPPING = {
    1: {"name": "Fill", "email": ['jayanti@moontechnolabs.com', 'qa4@moontechnolabs.com', 'amplify.dev.tl@moontechnolabs.com'], "domains": ["www.fill.xyz", "www.fillhq.com", "api.fill.xyz"]},
    2: {"name": "iFax", "email": ['jayanti@moontechnolabs.com', 'qa4@moontechnolabs.com', 'amplify.dev.tl@moontechnolabs.com'], "domains": ["www.ifaxapp.com", ]}  

}

def delete_old_athena_table(table_name):
    try:
        # Log the table name before deletion attempt
        print(f"Attempting to delete table: {table_name}")

        # Perform the deletion query
        query = f"DROP TABLE IF EXISTS {table_name};"
        athena_client.start_query_execution(
            QueryString=query,
            QueryExecutionContext={'Database': ATHENA_DB},
            ResultConfiguration={'OutputLocation': ATHENA_OUTPUT}
        )
        print(f"Successfully initiated deletion for Athena table: {table_name}")
    except Exception as e:
        print(f"Error deleting table {table_name}: {str(e)}")

def lambda_handler(event, context):
    # Get yesterday's date
    yesterday = datetime.utcnow() - timedelta(days=1)
    date_str = yesterday.strftime('%Y_%m_%d')  # for table name
    s3_date_path = yesterday.strftime('%Y/%m/%d')  # for S3 path

    table_name = f"fill_api_alb_access_logs_{date_str}"
    s3_path = f"s3://{S3_BUCKET}/{S3_PREFIX}/{ACCOUNT_ID}/elasticloadbalancing/{REGION}/{s3_date_path}/"

   # Deletion: Table name for deletion (based on 2 days before today's date for deletion)
    cutoff_time = datetime.utcnow() - timedelta(days=2)
    delete_table_name = f"fill_api_alb_access_logs_{cutoff_time.strftime('%Y_%m_%d')}"

    # Log the table name before deletion attempt
    print(f"Table name for deletion: {delete_table_name}")

    # Deleting tables older than 24 hours (if applicable)
    if cutoff_time < datetime.utcnow() - timedelta(days=2):
        delete_old_athena_table(delete_table_name)


    # Athena DDL to create the table
    query = f"""
    CREATE EXTERNAL TABLE IF NOT EXISTS {table_name} (
        type string,
        time string,
        elb string,
        client_ip string,
        client_port int,
        target_ip string,
        target_port int,
        request_processing_time double,
        target_processing_time double,
        response_processing_time double,
        elb_status_code int,
        target_status_code string,
        received_bytes bigint,
        sent_bytes bigint,
        request_verb string,
        request_url string,
        request_proto string,
        user_agent string,
        ssl_cipher string,
        ssl_protocol string,
        target_group_arn string,
        trace_id string,
        domain_name string,
        chosen_cert_arn string,
        matched_rule_priority string,
        request_creation_time string,
        actions_executed string,
        redirect_url string,
        lambda_error_reason string,
        target_port_list string,
        target_status_code_list string,
        classification string,
        classification_reason string,
        conn_trace_id string
    )
    ROW FORMAT SERDE 'org.apache.hadoop.hive.serde2.RegexSerDe'
    WITH SERDEPROPERTIES (
        'serialization.format' = '1',
        'input.regex' = '([^ ]*) ([^ ]*) ([^ ]*) ([^ ]*):([0-9]*) ([^ ]*)[:-]([0-9]*) ([-.0-9]*) ([-.0-9]*) ([-.0-9]*) (|[-0-9]*) (-|[-0-9]*) ([-0-9]*) ([-0-9]*) \\"([^ ]*) (.*) (- |[^ ]*)\\" \\"([^\\"]*)\\" ([A-Z0-9-_]+) ([A-Za-z0-9.-]*) ([^ ]*) \\"([^\\"]*)\\" \\"([^\\"]*)\\" \\"([^\\"]*)\\" ([-.0-9]*) ([^ ]*) \\"([^\\"]*)\\" \\"([^\\"]*)\\" \\"([^ ]*)\\" \\"([^\\s]+?)\\" \\"([^\\s]+)\\" \\"([^ ]*)\\" \\"([^ ]*)\\" ?([^ ]*)?'
    )
    LOCATION '{s3_path}'
    """

    response = athena_client.start_query_execution(
        QueryString=query,
        QueryExecutionContext={'Database': ATHENA_DB},
        ResultConfiguration={'OutputLocation': 's3://fillhq-logs/athena-query-logs/'}
    )

    query_execution_id = response['QueryExecutionId']
    
    # Wait for the query to finish
    while True:
        query_status = athena_client.get_query_execution(QueryExecutionId=query_execution_id)
        status = query_status['QueryExecution']['Status']['State']
        
        if status in ['SUCCEEDED', 'FAILED', 'CANCELLED']:
            break
        time.sleep(5)

    if status != 'SUCCEEDED':
        return {
            'statusCode': 500,
            'body': f"Error creating table: {status}"
        }

    app_numbers = event.get("app_numbers", [])

    if not app_numbers:
        return {
            'statusCode': 400,
            'body': json.dumps('No app numbers provided')
        }

    # Initialize list to store responses for each app_number
    responses = []

    # Loop over each app_number in the provided list
    for app_number in app_numbers:
        # Check if the app_number is valid
        if app_number not in APP_MAPPING:
            responses.append({
                'statusCode': 400,
                'app_number': app_number,
                'message': 'Invalid app number provided'
            })
            continue

        # Get app details for the selected app_number
        app_details = APP_MAPPING[app_number]
        app_name = app_details["name"]
        recipient_email = app_details["email"]
        domains = app_details["domains"]
        
        # Create domain filters dynamically
        domain_filters = " OR ".join([f"request_url LIKE '%{domain}%'" for domain in domains])

        # Define the Athena query for top 100 by request count (number of requests)
        query_request_count = f"""
        SELECT request_url, avg(target_processing_time) AS avg_time, sum(target_processing_time) AS total_time, max(target_processing_time) AS max_time, COUNT(*) AS call_count
        FROM {table_name}
        WHERE date_parse(request_creation_time, '%Y-%m-%dT%H:%i:%s.%fZ') >= current_timestamp - interval '24' hour
        AND date_parse(request_creation_time, '%Y-%m-%dT%H:%i:%s.%fZ') < current_timestamp
        AND target_processing_time >= 0
        AND ({domain_filters})  -- Filter by domains and paths (if applicable)
        GROUP BY request_url
        ORDER BY call_count DESC
        LIMIT 100;
        """

        # Define the Athena query for top 100 by total time taken (request_processing_time + response_processing_time)
        query_time_taken = f"""
        SELECT request_url, avg(target_processing_time) AS avg_time, sum(target_processing_time) AS total_time, max(target_processing_time) AS max_time, COUNT(*) AS request_count
        FROM {table_name}
        WHERE date_parse(request_creation_time, '%Y-%m-%dT%H:%i:%s.%fZ') >= current_timestamp - interval '24' hour
        AND date_parse(request_creation_time, '%Y-%m-%dT%H:%i:%s.%fZ') < current_timestamp
        AND target_processing_time >= 0
        AND ({domain_filters})  -- Filter by domains and paths (if applicable)
        GROUP BY request_url
        ORDER BY avg_time DESC
        LIMIT 100;
        """
        
        # Start Athena query for top 100 by request count
        response_request_count = athena_client.start_query_execution(
            QueryString=query_request_count,
            QueryExecutionContext={'Database': ATHENA_DB},
            ResultConfiguration={'OutputLocation': 's3://fillhq-logs/athena-query-logs/'}
        )
        query_execution_id_request_count = response_request_count['QueryExecutionId']

        # Start Athena query for top 100 by total time taken
        response_time_taken = athena_client.start_query_execution(
            QueryString=query_time_taken,
            QueryExecutionContext={'Database': ATHENA_DB},
            ResultConfiguration={'OutputLocation': 's3://fillhq-logs/athena-query-logs/'}
        )
        query_execution_id_time_taken = response_time_taken['QueryExecutionId']

        # Wait for both queries to complete
        while True:
            response_request_count = athena_client.get_query_execution(QueryExecutionId=query_execution_id_request_count)
            response_time_taken = athena_client.get_query_execution(QueryExecutionId=query_execution_id_time_taken)
            
            status_request_count = response_request_count['QueryExecution']['Status']['State']
            status_time_taken = response_time_taken['QueryExecution']['Status']['State']

            # Break if both queries have completed
            if status_request_count in ['SUCCEEDED', 'FAILED', 'CANCELLED'] and status_time_taken in ['SUCCEEDED', 'FAILED', 'CANCELLED']:
                break

            time.sleep(5)

        # Check if both queries were successful
        if status_request_count == 'SUCCEEDED' and status_time_taken == 'SUCCEEDED':
            # Fetch results for the request count query
            result_request_count = athena_client.get_query_results(QueryExecutionId=query_execution_id_request_count)
            rows_request_count = result_request_count['ResultSet']['Rows']

            # Fetch results for the total time taken query
            result_time_taken = athena_client.get_query_results(QueryExecutionId=query_execution_id_time_taken)
            rows_time_taken = result_time_taken['ResultSet']['Rows']

            # Start constructing the HTML message with two tables
            html_body = f"""
            <html>
            <head>
                <style>
                    table {{
                        width: 100%;
                        border-collapse: collapse;
                    }}
                    table, th, td {{
                        border: 1px solid black;
                    }}
                    th, td {{
                        padding: 8px;
                        text-align: left;
                    }}
                    th {{
                        background-color: #f2f2f2;
                    }}
                </style>
            </head>
            <body>
                <h4>{app_name}: Top 100 Requests</h4>
                <table>
                    <tr>
                        <th>#</th>
                        <th>Total(s)</th>
                        <th>Avg(s)</th>
                        <th>Max(s)</th>
                        <th>Requests</th>
                        <th>URL</th>
                    </tr>
            """

            # Add rows for the top 100 requests (sorted by request count)
            for i, row in enumerate(rows_request_count[1:], 1):  # Skip header row
                request_url = row['Data'][0]['VarCharValue']
                avg_time = float(row['Data'][1]['VarCharValue'])  # Convert to float to format
                avg_time_formatted = f"{avg_time:.2f}"  # Format to 2 decimal places
                total_time = float(row['Data'][2]['VarCharValue'])  # Convert to float to format
                total_time_formatted = f"{total_time:.2f}"  # Format to 2 decimal places
                max_time = float(row['Data'][3]['VarCharValue'])  # Convert to float to format
                max_time_formatted = f"{max_time:.2f}"  # Format to 2 decimal places
                call_count = row['Data'][4]['VarCharValue']
                html_body += f"""
                    <tr>
                        <td>{i}</td>
                        <td>{total_time_formatted}</td>
                        <td>{avg_time_formatted}</td>
                        <td>{max_time_formatted}</td>
                        <td>{call_count}</td>
                        <td>{request_url}</td>
                    </tr>
                """

            html_body += f"""
                </table>

                <br /><br />
                <h4>{app_name} : Top 100 URLs by Duration</h4>
                <table>
                    <tr>
                        <th>#</th>
                        <th>Total(s)</th>
                        <th>Avg(s)</th>
                        <th>Max(s)</th>
                        <th>Requests</th>
                        <th>URL</th>
                    </tr>
            """

            # Add rows for the top 100 by total time taken (formatted to 2 decimal places)
            for i, row in enumerate(rows_time_taken[1:], 1):  # Skip header row
                request_url = row['Data'][0]['VarCharValue']
                avg_time = float(row['Data'][1]['VarCharValue'])  # Convert to float to format
                avg_time_formatted = f"{avg_time:.2f}"  # Format to 2 decimal places
                total_time = float(row['Data'][2]['VarCharValue'])  # Convert to float to format
                total_time_formatted = f"{total_time:.2f}"  # Format to 2 decimal places
                max_time = float(row['Data'][3]['VarCharValue'])  # Convert to float to format
                max_time_formatted = f"{max_time:.2f}"  # Format to 2 decimal places
                request_count = row['Data'][4]['VarCharValue']
                html_body += f"""
                    <tr>
                        <td>{i}</td>
                        <td>{total_time_formatted}</td>
                        <td>{avg_time_formatted}</td>
                        <td>{max_time_formatted}</td>
                        <td>{request_count}</td>
                        <td>{request_url}</td>
                    </tr>
                """

            html_body += """
                </table>
            </body>
            </html>
            """

            # Send the HTML email via SES
            try:
                response = ses_client.send_email(
                    Source=SENDER,
                    Destination={
                        'ToAddresses': recipient_email,
                    },
                    Message={
                        'Subject': {
                            'Data': f'{app_name}: Top 100 Requests Report'
                        },
                        'Body': {
                            'Html': {
                                'Data': html_body
                            }
                        }
                    }
                )

                responses.append({
                    'statusCode': 200,
                    'app_number': app_number,
                    'message': f'Successfully sent email to {recipient_email}'
                })

            except Exception as e:
                responses.append({
                    'statusCode': 500,
                    'app_number': app_number,
                    'message': f"Error sending SES message: {str(e)}"
                })

        else:
            responses.append({
                'statusCode': 500,
                'app_number': app_number,
                'message': 'One or both Athena queries failed'
            })

    return {
        'statusCode': 200,
        'body': json.dumps(responses)
    }