import boto3
import time
from datetime import datetime, timedelta
import json

# Initialize AWS clients
athena_client = boto3.client('athena', region_name='us-east-1')  # Athena region (Oregon)
ses_client = boto3.client('ses', region_name='us-east-1')  # SES region (Virginia)

AWS_REGION = 'us-east-1'  # Athena region (Oregon)
DATABASE = 'sampledb'  # Athena Database
SENDER = 'Moon Automation <noreply@moontechnolabs.com>'  # SES verified sender email
TABLE = 'lb_logs' # Need to change the table name.

# App Mapping for selecting domains and email based on app number
APP_MAPPING = {
    1: {"name": "MD/SSH", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "md.team@moonapps.xyz"], "domains": ["moondialer.moontechnolabs.com", "moondialer2.moontechnolabs.com", "call.moonapps.xyz", "md2.moonapps.xyz", "ssa.moonapps.xyz", "app.moonapps.xyz", "ssh.moonapps.xyz"], "paths": []},
    2: {"name": "Moon HRM Web App", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "moonhrmbackendteam@moontechnolabs.com"], "domains": ["inout.moontechnolabs.com", "inout-api.moontechnolabs.com", "sso.moontechnolabs.com", "https://hrm-api.moonapps.xyz"], "paths": []},
    3: {"name": "MI Web App", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com","mibackendteam@mooninvoice.com"], "domains": ["https://mooninvoice.com", "https://www.mooninvoice.com", "www.mooninvoice.com"], "paths": ["/live_webapp"]},
    4: {"name": "MI Admin & Cron", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "mibackendteam@mooninvoice.com"], "domains": ["admin.mooninvoice.com", "betanew.mooninvoice.com", "admin2.mooninvoice.com", "reseller.moontechnolabs.com"], "paths": ["/cron", ""]},
    5: {"name": "MTPL", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "mtplteam@moontechnolabs.com", "mtpl-seo@moontechnolabs.com"], "domains": ["https://moontechnolabs.in", "www.moontechnolabs.in", "https://moontechnolabs.uk", "www.moontechnolabs.uk", "www.moontechnolabs.com", "https://moontechnolabs.com", "jp.moontechnolabs.com", "www.appsdevelopmentcompanies.co.uk", "appsdevelopmentcompanies.co.uk", "bigdatacentric.com", "moontechnolabs.xyz"], "paths": []},
    6: {"name": "Moon Map", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "moon-map@moontechnolabs.com"], "domains": ["map.moonapps.xyz"], "paths": []},
    7: {"name": "Moon Apps", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "miseo@mooninvoice.com"], "domains": ["https://moonapps.xyz", "www.moonapps.xyz"], "paths": []},
    8: {"name": "MI App", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com","mibackendteam@mooninvoice.com"], "domains": ["https://mooninvoice.com/", "www.mooninvoice.com", "https://www.mooninvoice.com/"], "paths": ["/mi", "/api"]},
    9: {"name": "MI Website", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "mibackendteam@mooninvoice.com", "miseo@mooninvoice.com"], "domains": ["https://mooninvoice.com", "www.mooninvoice.com", "mtplapi.mooninvoice.com", "staging.mooninvoice.com", "app.billiboy.online", "api.billiboy.online"], "paths": [""]},
    10: {"name": "Moon HRM", "email": ["devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "moonhrmbackendteam@moontechnolabs.com", "miseo@mooninvoice.com"], "domains": ["moonhrm.com"], "paths": []},
    11: {"name": "Testing Report", "email": ["dipesh@moontechnolabs.com"], "domains": ["inout.moontechnolabs.com", "inout-api.moontechnolabs.com", "sso.moontechnolabs.com", "https://hrm-api.moonapps.xyz"], "paths": []},
}

def get_date_range(report_type):
    """
    Get date range based on report type
    report_type: 1 = Weekly, 2 = Daily
    """
    now = datetime.now()
    
    if report_type == 1:  # Weekly report
        this_week_monday = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
        start_time = this_week_monday - timedelta(days=7)
        end_time = this_week_monday - timedelta(seconds=1)
        period_name = "Weekly"
    elif report_type == 2:  # Daily report
        yesterday = (now - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        start_time = yesterday
        end_time = yesterday.replace(hour=23, minute=59, second=59)
        period_name = "Daily"
    else:
        raise ValueError("Invalid report_type. Use 1 for Weekly or 2 for Daily")
    
    return start_time, end_time, period_name

def build_date_filter_conditions(start_time, end_time):
    """
    Build optimized date filter conditions using year, month, day columns
    """
    start_year = start_time.year
    end_year = end_time.year
    start_month = start_time.month
    end_month = end_time.month
    start_day = start_time.day
    end_day = end_time.day
    
    # Year condition
    if start_year == end_year:
        year_condition = f"year = '{start_year}'"
    else:
        year_condition = f"year BETWEEN '{start_year}' AND '{end_year}'"
    
    # Month condition
    if start_year == end_year and start_month == end_month:
        month_condition = f"month = '{start_month:02d}'"
    elif start_year == end_year:
        month_condition = f"month BETWEEN '{start_month:02d}' AND '{end_month:02d}'"
    else:
        # Different years - need to handle this case
        month_condition = f"(year = '{start_year}' AND month >= '{start_month:02d}') OR (year = '{end_year}' AND month <= '{end_month:02d}')"
        if end_year - start_year > 1:
            month_condition += f" OR (year BETWEEN '{start_year + 1}' AND '{end_year - 1}')"
    
    # Day condition
    if start_year == end_year and start_month == end_month and start_day == end_day:
        day_condition = f"day = '{start_day:02d}'"
    elif start_year == end_year and start_month == end_month:
        day_condition = f"day BETWEEN '{start_day:02d}' AND '{end_day:02d}'"
    else:
        # Different months or years - use day BETWEEN for the range
        day_condition = f"day BETWEEN '{start_day:02d}' AND '{end_day:02d}'"
    
    # Time condition (keep the original time BETWEEN for precise filtering)
    time_condition = f"time BETWEEN '{start_time.strftime('%Y-%m-%dT%H:%M:%S')}' AND '{end_time.strftime('%Y-%m-%dT%H:%M:%S')}'"
    
    return year_condition, month_condition, day_condition, time_condition

def lambda_handler(event, context):
    app_numbers = event.get("app_numbers", [])
    report_type = event.get("report_type", 1)  # Default to weekly if not specified

    if not app_numbers:
        return {
            'statusCode': 400,
            'body': json.dumps('No app numbers provided')
        }
    
    if report_type not in [1, 2]:
        return {
            'statusCode': 400,
            'body': json.dumps('Invalid report_type. Use 1 for Weekly or 2 for Daily')
        }

    # Get date range based on report type
    try:
        start_time, end_time, period_name = get_date_range(report_type)
    except ValueError as e:
        return {
            'statusCode': 400,
            'body': json.dumps(str(e))
        }

    start_str = start_time.strftime("%b %d, %Y")
    end_str = end_time.strftime("%b %d, %Y")

    # Build optimized date filter conditions
    year_condition, month_condition, day_condition, time_condition = build_date_filter_conditions(start_time, end_time)

    # Initialize list to store responses for each app_number
    responses = []

    # Excluded paths for MI App (app number 5)
    excluded_paths_mi = ["/live_webapp", "/mi", "/api", "/cron"]  # Add paths to exclude here
    excluded_paths_ssh = ["/ssh"]
    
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
        paths = app_details["paths"]
        
        # Create domain filters dynamically
        domain_filters = " OR ".join([f"request_url LIKE '%{domain}%'" for domain in domains])

        # Exclude paths based on the app number
        if app_number == 9:  # MI website
            # For MI App, exclude certain paths
            exclusion_filters = " AND ".join([f"request_url NOT LIKE '%{path}%'" for path in excluded_paths_mi])
            full_filters = f"({domain_filters}) AND ({exclusion_filters})"
        elif app_number == 1:
            moondialer_domains = ["moondialer.moontechnolabs.com", "moondialer2.moontechnolabs.com"]
            exclusion_filters = " AND ".join([f"request_url NOT LIKE '%/ssh%'" for domain in moondialer_domains])
            # Include '/ssh' for ssh.moonapps.xyz domain
            ssh_inclusion_filter = "request_url LIKE '%/ssh%' AND request_url LIKE '%ssh.moonapps.xyz%'" 
            # Create domain filters for general domains
            general_domain_filters = " OR ".join([f"request_url LIKE '%{domain}%'" for domain in domains])
            # Combine the exclusion filters for moondialer domains with inclusion of /ssh for ssh.moonapps.xyz
            full_filters = f"({general_domain_filters}) AND ({exclusion_filters}) OR ({ssh_inclusion_filter})"
        elif app_number == 8:  # MI App
            exclusion_blog_filters = "request_url LIKE '%/blog%' OR request_url LIKE '%/docs%'"            
            path_filters = " OR ".join([f"request_url LIKE '%{path}%'" for path in ['/mi', '/api']])

            # Full filter with exclusion of /blog paths
            full_filters = f"({domain_filters}) AND ({path_filters}) AND NOT ({exclusion_blog_filters})"        
        elif app_number == 4:  # MI Admin & Cron
            path_filters = " OR ".join([f"request_url LIKE '%{path}%'" for path in ['/cron']])
            other_domains_filter = " OR ".join([f"request_url LIKE '%{domain}%'" for domain in ["admin.mooninvoice.com", "admin2.mooninvoice.com", "betanew.mooninvoice.com", "reseller.moontechnolabs.com"]])
            full_filters = f"({other_domains_filter}) OR ({domain_filters}) AND ({path_filters})"
        else:
            # If paths exist (for other apps), create path filters as well
            if paths:
                path_filters = " OR ".join([f"request_url LIKE '%{path}%'" for path in paths])
                full_filters = f"({domain_filters}) AND ({path_filters})"
            else:
                full_filters = domain_filters
        
        # Define the Athena query for top 100 by request count (number of requests)
        query_request_count = f"""
        SELECT 
            request_url, 
            avg(target_processing_time) AS avg_time, 
            sum(target_processing_time) AS total_time, 
            max(target_processing_time) AS max_time, 
            COUNT(*) AS call_count
        FROM {TABLE}
        WHERE 
            {year_condition} AND 
            {month_condition} AND 
            {day_condition} AND 
            {time_condition} AND 
            target_processing_time >= 0 AND 
            ({full_filters})
        GROUP BY request_url
        ORDER BY call_count DESC
        LIMIT 100;
        """

        # Define the Athena query for top 100 by total time taken (request_processing_time + response_processing_time)
        query_time_taken = f"""
        SELECT 
            request_url, 
            avg(target_processing_time) AS avg_time, 
            sum(target_processing_time) AS total_time, 
            max(target_processing_time) AS max_time, 
            COUNT(*) AS request_count
        FROM {TABLE}
        WHERE 
            {year_condition} AND 
            {month_condition} AND 
            {day_condition} AND 
            {time_condition} AND 
            target_processing_time >= 0 AND 
            ({full_filters})
        GROUP BY request_url
        ORDER BY avg_time DESC
        LIMIT 100;
        """
        
        # Start Athena query for top 100 by request count
        response_request_count = athena_client.start_query_execution(
            QueryString=query_request_count,
            QueryExecutionContext={'Database': DATABASE},
            ResultConfiguration={'OutputLocation': 's3://mi-access-logs/lambda_query/'}
        )
        query_execution_id_request_count = response_request_count['QueryExecutionId']

        # Start Athena query for top 100 by total time taken
        response_time_taken = athena_client.start_query_execution(
            QueryString=query_time_taken,
            QueryExecutionContext={'Database': DATABASE},
            ResultConfiguration={'OutputLocation': 's3://mi-access-logs/lambda_query/'}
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
                        white-space: nowrap;
                        font-size: 12px;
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
                <h4>{app_name}: {period_name} Top 100 Requests for {start_str} to {end_str}</h4>
                <div class="table-container">
                    <table>
                        <tr>
                            <th style="max-width: 30px; width: 20px;">#</th>
                            <th style="max-width: 45px; width: 45px;">Total(s)</th>
                            <th style="max-width: 40px; width: 40px;">Avg(s)</th>
                            <th style="max-width: 45px; width: 45px;">Max(s)</th>
                            <th style="max-width: 55px; width: 55px;">Requests</th>
                            <th style="min-width: 2200px;">URL</th>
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

                # Get color for avg_time
                avg_time_color = get_color_for_avg_time(avg_time)

                html_body += f"""
                    <tr>
                        <td>{i}</td>
                        <td>{total_time_formatted}</td>
                        <td style="color: {avg_time_color}; font-weight: {'bold' if avg_time_color != 'black' else 'normal'};">{avg_time_formatted}</td>
                        <td>{max_time_formatted}</td>
                        <td>{call_count}</td>
                        <td style="min-width: 2200px;>{request_url}</td>
                    </tr>
                """

            html_body += f"""
                    </table>
                </div>
                
                <br /><br />
                <h4>{app_name} : {period_name} Top 100 URLs by Duration for {start_str} to {end_str}</h4>
                <div class="table-container">
                    <table>
                        <tr>
                            <th style="max-width: 30px; width: 20px;">#</th>
                            <th style="max-width: 45px; width: 45px;">Total(s)</th>
                            <th style="max-width: 40px; width: 40px;">Avg(s)</th>
                            <th style="max-width: 45px; width: 45px;">Max(s)</th>
                            <th style="max-width: 55px; width: 55px;">Requests</th>
                            <th style="min-width: 2200px;>URL</th>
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

                # Get color for avg_time
                avg_time_color = get_color_for_avg_time(avg_time)

                html_body += f"""
                    <tr>
                        <td>{i}</td>
                        <td>{total_time_formatted}</td>
                        <td style="color: {avg_time_color}; font-weight: {'bold' if avg_time_color != 'black' else 'normal'};">{avg_time_formatted}</td>
                        <td>{max_time_formatted}</td>
                        <td>{request_count}</td>
                        <td style="min-width: 2200px;>{request_url}</td>
                    </tr>
                """

            html_body += """
                        </table>
                    </div>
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
                            'Data': f'{app_name}: {period_name} Top 100 Requests Report'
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
                    'report_type': period_name,
                    'date_range': f'{start_str} to {end_str}',
                    'message': f'Successfully sent {period_name.lower()} email to {recipient_email}'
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

def get_color_for_avg_time(avg_time):
    """
    Returns the appropriate color based on average time
    < 0.5s = black (normal)
    >= 0.5s and < 1s = orange
    >= 1s = red
    """
    if avg_time >= 1.0:
        return "red"
    elif avg_time >= 0.5:
        return "orange"
    else:
        return "black"