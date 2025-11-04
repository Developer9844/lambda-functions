import json
import boto3
import time
import urllib.parse
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import logging

logger = logging.getLogger()
logger.setLevel(logging.INFO)

athena_client = boto3.client('athena', region_name='us-east-1')  # Athena region (Oregon)
ses_client = boto3.client('ses', region_name='us-east-1')  # SES region (Virginia)

# Configuration
AWS_REGION = 'us-east-1'
ATHENA_DATABASE = "sampledb"  # Your Athena database name
ATHENA_TABLE = "lb_logs"      # Your load balancer logs table name
ATHENA_OUTPUT_LOCATION = "s3://mi-access-logs/lambda_query/"  # Your S3 bucket for Athena results
EMAIL_RECIPIENTS = [
    "devops.team@moontechnolabs.com",
    "jayanti@moontechnolabs.com"
]
SENDER = 'Moon Automation <noreply@moontechnolabs.com>'

APP_MAPPING = {
    1: {"name": "MD/SSH", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "md.team@moonapps.xyz"], "domains": ["https://moondialer.moontechnolabs.com", "https://moondialer2.moontechnolabs.com", "https://call.moonapps.xyz", "https://md2.moonapps.xyz", "https://ssa.moonapps.xyz", "https://app.moonapps.xyz", "https://ssh.moonapps.xyz"], "paths": []},
    2: {"name": "Moon HRM Web App", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "moonhrmbackendteam@moontechnolabs.com"], "domains": ["https://inout.moontechnolabs.com", "https://inout-api.moontechnolabs.com", "https://sso.moontechnolabs.com", "https://hrm-api.moonapps.xyz"], "paths": []},
    3: {"name": "MI Web App", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com","mibackendteam@mooninvoice.com"], "domains": ["https://mooninvoice.com", "https://www.mooninvoice.com"], "paths": ["/live_webapp"]},
    4: {"name": "MI Admin & Cron", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "mibackendteam@mooninvoice.com"], "domains": ["https://admin.mooninvoice.com", "https://betanew.mooninvoice.com", "https://admin2.mooninvoice.com", "https://reseller.moontechnolabs.com"], "paths": ["/cron", ""]},
    5: {"name": "MTPL", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "mtplteam@moontechnolabs.com", "mtpl-seo@moontechnolabs.com"], "domains": ["https://moontechnolabs.in", "https://www.moontechnolabs.in", "https://moontechnolabs.uk", "https://www.moontechnolabs.uk", "https://www.moontechnolabs.com", "https://moontechnolabs.com", "https://jp.moontechnolabs.com", "https://www.appsdevelopmentcompanies.co.uk", "https://appsdevelopmentcompanies.co.uk", "https://bigdatacentric.com", "https://moontechnolabs.xyz","https://www.bigdatacentric.com"], "paths": []},
    6: {"name": "Moon Map", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "moon-map@moontechnolabs.com"], "domains": ["https://map.moonapps.xyz"], "paths": []},
    7: {"name": "Moon Apps", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "miseo@mooninvoice.com"], "domains": ["https://moonapps.xyz", "https://www.moonapps.xyz","https://moonapps.co", "https://www.moonapps.co","https://moonapps.io", "https://www.moonapps.io"], "paths": []},
    8: {"name": "MI App", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com","mibackendteam@mooninvoice.com"], "domains": ["https://mooninvoice.com/", "https://www.mooninvoice.com"], "paths": ["/mi", "/api"]},
    9: {"name": "MI Website", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "mibackendteam@mooninvoice.com", "miseo@mooninvoice.com"], "domains": ["https://mooninvoice.com", "https://www.mooninvoice.com", "https://mtplapi.mooninvoice.com", "https://staging.mooninvoice.com", "https://app.billiboy.online", "https://api.billiboy.online"], "paths": [""]},
    10: {"name": "Moon HRM", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "moonhrmbackendteam@moontechnolabs.com", "miseo@mooninvoice.com"], "domains": ["https://moonhrm.com","https://www.moonhrm.com"], "paths": []},
}

def lambda_handler(event, context):

    for record in event['Records']:
        sns_message = json.loads(record['Sns']['Message'])  

        # Extract only the Alarm Description
        alarm_description = sns_message.get("AlarmDescription", "No description available")
        new_state_value = sns_message.get("NewStateValue", "Unknown State")
        alarm_region = sns_message.get("Region", "Unknown region")

        if(new_state_value == 'OK'):
            logger.info(f"Alarm is OK, skipping query")
            return {
                'statusCode': 200,
                'body': json.dumps('WAF report sent successfully')
            }

        # Parse and format the StateChangeTime timestamp
        state_change_time_str = sns_message.get("StateChangeTime", "Unknown End Time")
        
        # Extract Period from Trigger object
        trigger = sns_message.get("Trigger", {})
        period = trigger.get("Period", "Unknown Period")
        
        if state_change_time_str != "Unknown End Time":
            try:
                # Parse the timestamp (format: 2025-09-18T13:56:12.411+0000)
                parsed_time = datetime.fromisoformat(state_change_time_str.replace('+0000', '+00:00'))
                
                # Create end_time with static seconds of 59
                end_time = parsed_time.replace(second=59, microsecond=0).strftime('%Y-%m-%dT%H:%M:%S')
                
                # Create start_time by subtracting period seconds
                if isinstance(period, int) and period > 0:
                    start_time_dt = parsed_time - timedelta(seconds=period)
                else:
                    # Fallback to 300 seconds if period is invalid
                    logger.warning(f"Invalid period value: {period}, using default 300 seconds")
                    start_time_dt = parsed_time - timedelta(seconds=300)
                
                start_time = start_time_dt.replace(second=00, microsecond=0).strftime('%Y-%m-%dT%H:%M:%S')
                
                logger.info(f"Parsed timestamps - Start: {start_time}, End: {end_time}, Period: {period}")
                
                # Extract year, month, and day from timestamps for query optimization
                start_dt = datetime.strptime(start_time, '%Y-%m-%dT%H:%M:%S')
                end_dt = datetime.strptime(end_time, '%Y-%m-%dT%H:%M:%S')
                
                start_year = start_dt.year
                start_month = start_dt.month
                start_day = start_dt.day
                
                end_year = end_dt.year
                end_month = end_dt.month
                end_day = end_dt.day
                
                # Build dynamic WHERE conditions based on date ranges
                where_conditions = []
                
                # Year condition
                if start_year == end_year:
                    where_conditions.append(f"year = '{start_year}'")
                else:
                    where_conditions.append(f"year BETWEEN '{start_year}' AND '{end_year}'")
                
                # Month condition
                if start_year == end_year and start_month == end_month:
                    where_conditions.append(f"month = '{start_month:02d}'")
                elif start_year == end_year:
                    where_conditions.append(f"month BETWEEN '{start_month:02d}' AND '{end_month:02d}'")
                else:
                    # Different years - use month BETWEEN for simplicity
                    where_conditions.append(f"month BETWEEN '{start_month:02d}' AND '{end_month:02d}'")
                
                # Day condition
                if start_year == end_year and start_month == end_month and start_day == end_day:
                    where_conditions.append(f"day = '{start_day:02d}'")
                elif start_year == end_year and start_month == end_month:
                    where_conditions.append(f"day BETWEEN '{start_day:02d}' AND '{end_day:02d}'")
                else:
                    # Different months or years - use day BETWEEN for simplicity
                    where_conditions.append(f"day BETWEEN '{start_day:02d}' AND '{end_day:02d}'")
                
                # Time condition
                where_conditions.append(f"time BETWEEN '{start_time}' AND '{end_time}'")
                where_conditions.append("actions_executed='waf'")
                
                where_clause = " AND ".join(where_conditions)
                
                logger.info(f"Generated WHERE clause: {where_clause}")
                
            except Exception as e:
                logger.error(f"Error parsing timestamp: {str(e)}")
                start_time = "Unknown Start Time"
                end_time = "Unknown End Time"
                where_clause = f"time BETWEEN '{start_time}' AND '{end_time}' AND actions_executed='waf'"
        else:
            start_time = "Unknown Start Time"
            end_time = "Unknown End Time"
            where_clause = f"time BETWEEN '{start_time}' AND '{end_time}' AND actions_executed='waf'"

        if(start_time == "Unknown Start Time" or end_time == "Unknown End Time"):
            logger.error(f"Unknown Start Time or End Time, skipping query")
            return {
                'statusCode': 200,
                'body': json.dumps('WAF report sent successfully')
            }

        sql_query = f"""
            SELECT 
                time,
                client_ip,
                request_verb,
                request_url,
                user_agent
            FROM {ATHENA_TABLE}
            WHERE 
                {where_clause}
            ORDER BY time DESC
        """

        response_request_count = athena_client.start_query_execution(
            QueryString=sql_query,
            QueryExecutionContext={'Database': ATHENA_DATABASE},
            ResultConfiguration={'OutputLocation': ATHENA_OUTPUT_LOCATION}
        )
        query_execution_id = response_request_count['QueryExecutionId']

        while True:
            response = athena_client.get_query_execution(QueryExecutionId=query_execution_id)
            status = response['QueryExecution']['Status']['State']
            if status in ['SUCCEEDED', 'FAILED', 'CANCELLED']:
                break
                
            time.sleep(5)

        if status == 'SUCCEEDED':
            results = athena_client.get_query_results(QueryExecutionId=query_execution_id)
            rows_request_count = results['ResultSet']['Rows']

            # Group rows by app based on domain mapping
            app_groups = {}
            
            for i, row in enumerate(rows_request_count[1:], 1):
                timestamp = row['Data'][0]['VarCharValue']
                client_ip = row['Data'][1]['VarCharValue']
                request_verb = row['Data'][2]['VarCharValue']
                request_url = row['Data'][3]['VarCharValue']
                user_agent = row['Data'][4]['VarCharValue']
                
                # Extract domain from request_url
                try:
                    parsed_url = urllib.parse.urlparse(request_url)
                    # Strip port number from hostname for matching
                    domain_without_protocol = parsed_url.hostname or parsed_url.netloc.split(':')[0]
                    domain = f"{parsed_url.scheme}://{domain_without_protocol}"
                    logger.info(f"Extracted domain: {domain}, hostname: {domain_without_protocol}")
                except Exception as e:
                    logger.warning(f"Could not parse URL: {request_url}, error: {str(e)}")
                    domain = "unknown"
                    domain_without_protocol = "unknown"
                
                # Find matching app - check both exact match and protocol-agnostic match
                matched_app = None
                for app_id, app_data in APP_MAPPING.items():
                    # First try exact match
                    if domain in app_data["domains"]:
                        matched_app = app_id
                        logger.info(f"Exact match found: {domain} -> App {app_id}")
                        break
                    
                    # Then try protocol-agnostic matching
                    for app_domain in app_data["domains"]:
                        try:
                            app_domain_without_protocol = urllib.parse.urlparse(app_domain).netloc
                            if domain_without_protocol == app_domain_without_protocol:
                                matched_app = app_id
                                logger.info(f"Protocol-agnostic match found: {domain_without_protocol} -> App {app_id} (from {app_domain})")
                                break
                        except Exception as e:
                            logger.warning(f"Error parsing app domain {app_domain}: {str(e)}")
                    
                    if matched_app:
                        break
                
                if not matched_app:
                    logger.info(f"No match found for domain: {domain} (hostname: {domain_without_protocol})")
                    matched_app = "unknown"
                
                # Create app group if it doesn't exist
                if matched_app not in app_groups:
                    if matched_app == "unknown":
                        app_groups[matched_app] = {
                            "name": "Unknown App",
                            "email": EMAIL_RECIPIENTS,  # Default recipients
                            "rows": []
                        }
                    else:
                        app_groups[matched_app] = {
                            "name": APP_MAPPING[matched_app]["name"],
                            "email": APP_MAPPING[matched_app]["email"],
                            "rows": []
                        }
                
                app_groups[matched_app]["rows"].append({
                    "index": i,
                    "timestamp": timestamp,
                    "client_ip": client_ip,
                    "request_verb": request_verb,
                    "request_url": request_url,
                    "user_agent": user_agent,
                    "domain": domain
                })
            
            # Send emails for each app group
            for app_id, app_data in app_groups.items():
                if not app_data["rows"]:  # Skip if no rows for this app
                    continue
                
                # Generate HTML for this app
                html_body = f"""
                <html>
                <head>
                    <style>
                        table {{
                            width: 100%;
                            border-collapse: collapse;
                            white-space: nowrap;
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
                        wbr {{ 
                            display: none !important; 
                        }}
                        .table-container {{
                            overflow-x: auto;
                        }}
                    </style>
                </head>
                <body>
                    <h4>{app_data["name"]} - Top {len(app_data["rows"])} Requests Blocked by WAF</h4>
                    <div class="table-container">
                        <table >
                            <tr>
                                <th>#</th>
                                <th>Time</th>
                                <th>Client IP</th>
                                <th>Request Verb</th>
                                <th>Request URL</th>
                                <th>User Agent</th>
                            </tr>
                """

                # Add rows for blocked requests
                for row_data in app_data["rows"]:
                    html_body += f"""
                        <tr>
                            <td>{row_data["index"]}</td>
                            <td>{row_data["timestamp"]}</td>
                            <td>{row_data["client_ip"]}</td>
                            <td>{row_data["request_verb"]}</td>
                            <td>{row_data["request_url"]}</td>
                            <td>{row_data["user_agent"]}</td>
                        </tr>
                    """

                html_body += """
                        </table>
                    </div>
                </body>
                </html>
                """

                # Send email for this app
                try:
                    response = ses_client.send_email(
                        Source=SENDER,
                        Destination={
                            'ToAddresses': app_data["email"],
                        },
                        Message={
                            'Subject': {
                                'Data': f'{app_data["name"]} - Top {len(app_data["rows"])} Requests Blocked by WAF'
                            },
                            'Body': {
                                'Html': {
                                    'Data': html_body
                                }
                            }
                        }
                    )
                    
                    logger.info(f'Successfully sent WAF report email to {app_data["email"]} for {app_data["name"]}')
                    
                except Exception as e:
                    logger.error(f"Error sending SES message for {app_data["name"]}: {str(e)}")
            
        else:
            logger.error(f"Query failed with status: {status}")
            return {
                'statusCode': 500,
                'body': json.dumps(f'Query failed with status: {status}')
            }

    return {
            'statusCode': 200,
            'body': json.dumps('WAF report sent successfully')
        }