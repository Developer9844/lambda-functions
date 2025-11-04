import boto3
import json
import os
from datetime import datetime, timedelta
import logging

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# AWS clients
pi_client = boto3.client('pi', region_name='us-east-1')
ses_client = boto3.client('ses', region_name='us-east-1')

# Configuration
DB_IDENTIFIER = "db-EHUUYYVHVAECLPVMN7EY2ZIYKE"
EMAIL_RECIPIENTS = ["devops.team@moontechnolabs.com","jayanti@moontechnolabs.com","mibackendteam@mooninvoice.com","moonhrmbackendteam@moontechnolabs.com"]
SENDER = "Moon Automation <noreply@moontechnolabs.com>"

def format_sql_query(sql_text):
    """Format SQL query for better readability"""
    import re
    
    # Remove extra whitespace and normalize
    sql_text = re.sub(r'\s+', ' ', sql_text)
    
    # Add line breaks for major SQL keywords
    keywords = ['SELECT', 'FROM', 'WHERE', 'INNER JOIN', 'LEFT JOIN', 'RIGHT JOIN', 
                'JOIN', 'GROUP BY', 'ORDER BY', 'HAVING', 'LIMIT', 'UNION', 
                'CASE', 'WHEN', 'THEN', 'END', 'AND', 'OR']
    
    formatted = sql_text
    for keyword in keywords:
        # Add newline before keyword (case insensitive)
        formatted = re.sub(f'\\b{keyword}\\b', f'\n{keyword}', formatted, flags=re.IGNORECASE)
    
    # Clean up multiple newlines and trim
    formatted = re.sub(r'\n+', '\n', formatted)
    formatted = '\n'.join(line.strip() for line in formatted.split('\n'))
    
    return formatted.strip()

def lambda_handler(event, context):
    try:
        # Parse SNS message from CloudWatch Alarm
        for record in event['Records']:
            sns_message = json.loads(record['Sns']['Message'])
            
            # Extract alarm details
            alarm_name = sns_message.get("AlarmName", "Unknown Alarm")
            alarm_description = sns_message.get("AlarmDescription", "No description available")
            new_state_value = sns_message.get("NewStateValue", "Unknown State")
            alarm_region = sns_message.get("Region", "Unknown region")
            
            # Skip if alarm state is OK
            if new_state_value == 'OK':
                logger.info(f"Alarm {alarm_name} is OK, skipping query")
                return {
                    'statusCode': 200,
                    'body': json.dumps('Alarm is OK, no report needed')
                }
            
            # Parse StateChangeTime to get end_time
            state_change_time_str = sns_message.get("StateChangeTime", "Unknown End Time")
            
            # Extract Period from Trigger object
            trigger = sns_message.get("Trigger", {})
            period = trigger.get("Period", 300)  # Default to 300 seconds (5 minutes)
            
            if state_change_time_str != "Unknown End Time":
                try:
                    # Parse the timestamp (format: 2025-09-18T13:56:12.411+0000)
                    parsed_time = datetime.fromisoformat(state_change_time_str.replace('+0000', '+00:00'))
                    
                    # Create end_time with static seconds of 59
                    end_time = parsed_time.replace(second=59, microsecond=0)
                    
                    # Create start_time by subtracting period seconds
                    if isinstance(period, int) and period > 0:
                        start_time = parsed_time - timedelta(seconds=period)
                    else:
                        # Fallback to 300 seconds if period is invalid
                        logger.warning(f"Invalid period value: {period}, using default 300 seconds")
                        start_time = parsed_time - timedelta(seconds=300)
                    
                    # Reset start_time seconds to 00
                    start_time = start_time.replace(second=0, microsecond=0)
                    
                    logger.info(f"Parsed timestamps - Start: {start_time}, End: {end_time}, Period: {period}")
                    
                except Exception as e:
                    logger.error(f"Error parsing timestamp: {str(e)}")
                    return {
                        'statusCode': 500,
                        'body': json.dumps(f'Error parsing timestamp: {str(e)}')
                    }
            else:
                logger.error(f"Unknown StateChangeTime, cannot proceed")
                return {
                    'statusCode': 400,
                    'body': json.dumps('Unknown StateChangeTime')
                }
            
            logger.info(f"Fetching Performance Insights data for DB: {DB_IDENTIFIER}")
            logger.info(f"Time range: {start_time} to {end_time} (Period: {period} seconds)")
            
            # Get top queries by load from Performance Insights
            response = pi_client.describe_dimension_keys(
                ServiceType="RDS",
                Identifier=DB_IDENTIFIER,
                StartTime=start_time,
                EndTime=end_time,
                Metric="db.load.avg",
                GroupBy={"Group": "db.sql", "Limit": 10}
            )
            
            queries = response.get("Keys", [])
            if not queries:
                logger.info("No queries found during alarm period")
                return {
                    "statusCode": 200,
                    "body": json.dumps("No queries found during alarm period")
                }
            
            # Build HTML email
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
                <div class="header">
                    <h2>RDS - Performance Insights Report</h2>
                </div>
                
                <h3>Top {len(queries)} Queries by Database Load</h3>
                <table>
                    <tr>
                        <th>Rank</th>
                        <th>SQL Query</th>
                        <th>Load Weight</th>
                        <th>Avg Time (ms)</th>
                    </tr>
            """
            
            # Add each query row
            for rank, query in enumerate(queries, 1):
                logger.info(f"Query object #{rank}: {query}")
                dimensions = query.get("Dimensions", {})
                sql_text = dimensions.get("db.sql.statement", "N/A")
                load_weight = query.get("Total", 0)
                avg_time = query.get("Average", 0)
                
                sql_text = format_sql_query(sql_text)

                html_body += f"""
                    <tr>
                        <td class="rank">{rank}</td>
                        <td>{sql_text}</td>
                        <td class="load">{load_weight:.4f}</td>
                        <td class="load">{avg_time:.2f}</td>
                    </tr>
                """
            
            html_body += """
                </table>
            </body>
            </html>
            """
            
            # Send email via SES
            ses_client.send_email(
                Source=SENDER,
                Destination={'ToAddresses': EMAIL_RECIPIENTS},
                Message={
                    'Subject': {'Data': f"RDS: Top {len(queries)} Query Report"},
                    'Body': {'Html': {'Data': html_body}}
                }
            )
            
            logger.info(f"Performance Insights report sent successfully for alarm: {alarm_name}")
            return {
                "statusCode": 200,
                "body": json.dumps("Performance Insights report sent successfully")
            }
    
    except Exception as e:
        logger.error(f"Error: {str(e)}")
        return {
            "statusCode": 500,
            "body": json.dumps(f"Error: {str(e)}")
        }