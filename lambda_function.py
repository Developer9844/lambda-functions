import boto3
import json
import os
import html
from datetime import datetime, timedelta
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# AWS clients
pi_client = boto3.client('pi', region_name='us-east-1')
ses_client = boto3.client('ses', region_name='us-east-1')

# Configuration
DB_IDENTIFIER = os.environ['DB_IDENTIFIER']
EMAIL_RECIPIENTS = [
    "devops.team@moontechnolabs.com",
    "jayanti@moontechnolabs.com",
    "mibackendteam@mooninvoice.com",
    "moonhrmbackendteam@moontechnolabs.com"
]
SENDER = "Moon Automation <noreply@moontechnolabs.com>"


def format_sql_query(sql_text):
    """Format SQL query - remove line breaks and normalize whitespace"""
    import re
    sql_text = re.sub(r'\s+', ' ', sql_text)
    return sql_text.strip()


def extract_sql_id(key):
    """Extract SQL ID from different possible response shapes"""
    # Try newer shape: key['Dimension']['Value']
    dim_obj = key.get('Dimension')
    if isinstance(dim_obj, dict) and 'Value' in dim_obj:
        return dim_obj.get('Value')
    
    # Try older/alternate shape: key['Dimensions'] dict
    dimensions = key.get('Dimensions', {})
    if dimensions:
        return dimensions.get('db.sql.id') or dimensions.get('db.sql.digest')
    
    return None


def get_full_sql_text(sql_id):
    """Fetch full SQL text for a given SQL ID"""
    try:
        response = pi_client.get_dimension_key_details(
            ServiceType='RDS',
            Identifier=DB_IDENTIFIER,
            Group='db.sql',
            GroupIdentifier=sql_id
        )
        
        dimensions = response.get('Dimensions', [])
        if dimensions:
            item = dimensions[0]
            full_text = item.get('Value') or item.get('Description') or sql_id
            return format_sql_query(full_text)
        
        return sql_id
        
    except Exception as e:
        logger.warning(f"Could not fetch full SQL text for {sql_id}: {str(e)}")
        return f"[Error fetching query - ID: {sql_id}]"


def lambda_handler(event, context):
    try:
        for record in event['Records']:
            sns_message = json.loads(record['Sns']['Message'])

            alarm_name = sns_message.get("AlarmName", "Unknown Alarm")
            new_state_value = sns_message.get("NewStateValue", "Unknown State")

            # Skip if alarm reset to OK
            if new_state_value == 'OK':
                logger.info(f"Alarm {alarm_name} is OK, skipping report.")
                continue

            state_change_time_str = sns_message.get("StateChangeTime", None)
            trigger = sns_message.get("Trigger", {})
            period = trigger.get("Period", 300)

            if not state_change_time_str:
                logger.error("No StateChangeTime in message")
                continue

            try:
                parsed_time = datetime.fromisoformat(state_change_time_str.replace('+0000', '+00:00'))
                end_time = parsed_time.replace(second=59, microsecond=0)
                start_time = parsed_time - timedelta(seconds=int(period))
                start_time = start_time.replace(second=0, microsecond=0)
            except Exception as e:
                logger.error(f"Error parsing timestamp: {str(e)}")
                continue

            logger.info(f"Fetching Performance Insights for DB {DB_IDENTIFIER} from {start_time} to {end_time}")

            # Step 1: Get top SQL dimension keys
            response = pi_client.describe_dimension_keys(
                ServiceType='RDS',
                Identifier=DB_IDENTIFIER,
                StartTime=start_time,
                EndTime=end_time,
                Metric='db.load.avg',
                GroupBy={'Group': 'db.sql', 'Limit': 10}
            )

            keys = response.get("Keys", [])
            if not keys:
                logger.info("No SQL queries found in Performance Insights during alarm window.")
                continue

            # Extract dimension keys and metadata
            query_metadata = {}
            
            for key in keys:
                sql_id = extract_sql_id(key)
                
                if sql_id and sql_id not in query_metadata:
                    query_metadata[sql_id] = {
                        'load_weight': key.get('Total', 0),
                        'avg_time': key.get('Average', 0)
                    }

            dimension_keys = list(query_metadata.keys())
            
            if not dimension_keys:
                logger.warning("No valid SQL dimension keys found")
                continue

            logger.info(f"Found {len(dimension_keys)} SQL queries to fetch full text for")

            # Step 2: Fetch full SQL text in parallel
            sql_text_cache = {}
            
            with ThreadPoolExecutor(max_workers=5) as executor:
                # Submit all fetch tasks
                future_to_sql_id = {
                    executor.submit(get_full_sql_text, sql_id): sql_id 
                    for sql_id in dimension_keys
                }
                
                # Collect results as they complete
                for future in as_completed(future_to_sql_id):
                    sql_id = future_to_sql_id[future]
                    try:
                        sql_text = future.result()
                        sql_text_cache[sql_id] = sql_text
                    except Exception as e:
                        logger.error(f"Exception fetching SQL for {sql_id}: {e}")
                        sql_text_cache[sql_id] = f"[Error: {str(e)}]"

            # Build enriched queries
            enriched_queries = []
            for sql_id, metadata in query_metadata.items():
                enriched_queries.append({
                    'sql_text': sql_text_cache.get(sql_id, 'Query text unavailable'),
                    'load_weight': metadata['load_weight'],
                    'avg_time': metadata['avg_time']
                })

            logger.info(f"Successfully processed {len(enriched_queries)} queries")

            # Sort by load weight (highest first)
            enriched_queries.sort(key=lambda x: x['load_weight'], reverse=True)

            # Build HTML email
            html_body = f"""
            <html>
            <head>
                <style>
                    body {{
                        font-family: Arial, sans-serif;
                    }}
                    table {{
                        width: 100%;
                        border-collapse: collapse;
                        white-space: normal;
                        word-wrap: break-word;
                    }}
                    th, td {{
                        border: 1px solid #ddd;
                        padding: 8px;
                        vertical-align: top;
                    }}
                    th {{
                        background-color: #f2f2f2;
                        text-align: left;
                    }}
                    pre {{
                        white-space: pre-wrap;
                        word-wrap: break-word;
                        max-width: 100%;
                        font-size: 13px;
                    }}
                </style>
            </head>
            <body>
                <h3>Top {len(enriched_queries)} Queries by DB Load</h3>
                <table>
                    <tr>
                        <th>Rank</th>
                        <th>SQL Query</th>
                        <th>Load Weight</th>
                        <th>Avg Time (ms)</th>
                    </tr>
            """

            for rank, query_data in enumerate(enriched_queries, 1):
                sql_text = html.escape(query_data['sql_text'])
                load_weight = query_data['load_weight']
                avg_time = query_data['avg_time']

                if len(sql_text) > 4000:
                    sql_text = sql_text[:4000] + "...\n[TRUNCATED - query too long]"

                html_body += f"""
                    <tr>
                        <td>{rank}</td>
                        <td><pre>{sql_text}</pre></td>
                        <td>{load_weight:.4f}</td>
                        <td>{avg_time:.2f}</td>
                    </tr>
                """

            html_body += "</table></body></html>"

            # Send SES email
            try:
                ses_client.send_email(
                    Source=SENDER,
                    Destination={'ToAddresses': EMAIL_RECIPIENTS},
                    Message={
                        'Subject': {'Data': f"RDS CPU Alarm: {alarm_name} - Top {len(enriched_queries)} Queries"},
                        'Body': {'Html': {'Data': html_body}}
                    }
                )
                logger.info(f"Email sent successfully for alarm: {alarm_name}")

            except Exception as e:
                logger.error(f"SES email send failed: {e}")

        return {"statusCode": 200, "body": json.dumps("Lambda executed successfully.")}

    except Exception as e:
        logger.error(f"Unhandled error: {str(e)}", exc_info=True)
        return {"statusCode": 500, "body": json.dumps(f"Error: {str(e)}")}