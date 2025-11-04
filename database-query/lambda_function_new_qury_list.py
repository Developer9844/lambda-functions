import boto3
import time
import json
import re
from collections import defaultdict
from datetime import datetime, timedelta

# Initialize the clients
client = boto3.client('logs')
ses_client = boto3.client('ses')

# Define the user mappings for each app
app_user_mapping = {
    "MITest": {
        "users": [
            "mi_moon_dev[mi_moon_dev]", "mi_viewer[mi_viewer]", "mi_web_user[mi_web_user]", "miwebsite_moon[miwebsite_moon]"
        ],
        "emails": [
            "dipesh@moontechnolabs.com"
        ]
    },
    "MI": {
        "users": [
            "mi_moon_dev[mi_moon_dev]", "mi_viewer[mi_viewer]", "mi_web_user[mi_web_user]", "miwebsite_moon[miwebsite_moon]"
        ],
        "emails": [
            "devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "mibackendteam@mooninvoice.com"
        ]
    },
    "MI Admin": {
        "users": [
            "moonAdminDBUser[moonAdminDBUser]", "mi_admin[mi_admin]", "mi_admin_dev[mi_admin_dev]", "mi_admin_user[mi_admin_user]"
        ],
        "emails": [
            "devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "mibackendteam@mooninvoice.com"
        ]
    },
    "Moon HRM": {
        "users": [
            "moonHRMDbUser[moonHRMDbUser]", "clockinout_user[clockinout_user]", "hrmDBReadUser[hrmDBReadUser]"
        ],
        "emails": [
            "devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "moonhrmbackendteam@moontechnolabs.com"
        ]
    },
    "MTPL": {
        "users": [
            "moonapps[moonapps]", "mtpl_main_dev[mtpl_main_dev]", "mtpl_review_dev[mtpl_review_dev]", "appsdevcmpuk_dev[appsdevcmpuk_dev]", "globetech_dev[globetech_dev]",
            "BdcDBUser[BdcDBUser]", "billyBoyDBUser[billyBoyDBUser]"
        ],
        "emails": [
            "devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "mtplteam@moontechnolabs.com"
        ]
    },
    "MD/SSH": {
        "users": [
            "moon_md[moon_md]", "moonSSHDBUser[moonSSHDBUser]", "mtpl_md_dev[mtpl_md_dev]"
        ],
        "emails": [
            "devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "md.team@moonapps.xyz"
        ]
    },
    "Moon Map": {
        "users": [
            "YourMapDBUSer[YourMapDBUSer]"
        ],
        "emails": [
            "devops.team@moontechnolabs.com", "jayanti@moontechnolabs.com", "moon-map@moontechnolabs.com"
        ]
    }
}

def extract_sql_query_and_time(log_message):
    # Regular expression to extract SQL query, Query_time, and the User
    query_match = re.search(r"(select|insert|update|delete|replace|alter|create|drop|truncate|show|describe|begin|commit|rollback).*?;", log_message, re.DOTALL | re.IGNORECASE)
    time_match = re.search(r"Query_time: (\d+\.\d+)", log_message)
    user_match = re.search(r"User@Host: ([^ ]+)", log_message)
    
    if query_match and time_match and user_match:
        query = query_match.group(0).strip()  # Get the SQL query part
        query_time = float(time_match.group(1))  # Convert Query_time to float for calculations
        user_full = user_match.group(1)  # Extract the user executing the query
        user = user_full.split('[')[0] if '[' in user_full else user_full
        return query, query_time, user
    return None, None, None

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

def format_email_content(app_input, query_stats, start_time_ms, end_time_ms, period_name):
    start_dt = datetime.fromtimestamp(start_time_ms / 1000)
    end_dt = datetime.fromtimestamp(end_time_ms / 1000)
    start_str = start_dt.strftime("%b %d, %Y")
    end_str = end_dt.strftime("%b %d, %Y")
    
    # Format date range based on report type
    if period_name == "Daily":
        date_range = start_str  # For daily, just show the single date
        title = f"{app_input}: {period_name} Top 100 Queries - {date_range}"
    else:  # Weekly
        date_range = f"{start_str} to {end_str}"
        title = f"{app_input}: {period_name} Top 100 Queries - {date_range}"

    # Start building the email content for each app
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
            <h2>{title}</h2>
            <h4>Query List by Total Time</h4>
            <div class="table-container">
                <table>
                    <tr>
                        <th style="white-space: nowrap;">No</th>
                        <th style="white-space: nowrap;">Total Time</th>
                        <th style="white-space: nowrap;">Average Time</th>
                        <th style="white-space: nowrap;">Count</th>
                        <th style="white-space: nowrap;">Users</th>
                        <th style="min-width: 2200px;">Query</th>
                    </tr>
    """
    
    # Sort queries by total time in descending order
    sorted_by_time = sorted(query_stats.items(), key=lambda x: x[1]['total_time'], reverse=True)[:100]
    
    # Add sequential numbering
    no = 1
    for query, stats in sorted_by_time:
        average_time = stats['total_time'] / stats['count']  # Calculate average time
        total_time_rounded = round(stats['total_time'], 2)
        average_time_rounded = round(average_time, 2)
        users_list = ', '.join(stats['users'])  # Join the set of users into a string

        # Get color for avg_time
        avg_time_color = get_color_for_avg_time(average_time)

        html_body += f"""
        <tr>
            <td>{no}</td>
            <td>{total_time_rounded}</td>
            <td style="color: {avg_time_color}; font-weight: {'bold' if avg_time_color != 'black' else 'normal'};">{average_time_rounded}</td>
            <td>{stats['count']}</td>
            <td>{users_list}</td>
            <td style="min-width: 2200px;">{query}</td>
        </tr>
        """
        no += 1
    
    html_body += "</table><br /><br />"
    
    # Add another table for sorting by count
    html_body += "<h4>Query List by Count</h4>"
    html_body += """
    <table>
        <tr>
            <th style="white-space: nowrap;">No</th>
            <th style="white-space: nowrap;">Total Time</th>
            <th style="white-space: nowrap;">Average Time</th>
            <th style="white-space: nowrap;">Count</th>
            <th style="white-space: nowrap;">Users</th>
            <th style="min-width: 2200px;">Query</th>
        </tr>
    """
    
    # Sort queries by count in descending order
    sorted_by_count = sorted(query_stats.items(), key=lambda x: x[1]['count'], reverse=True)[:100]
    
    # Add sequential numbering
    no = 1
    for query, stats in sorted_by_count:
        average_time = stats['total_time'] / stats['count']  # Calculate average time
        total_time_rounded = round(stats['total_time'], 2)
        average_time_rounded = round(average_time, 2)
        users_list = ', '.join(stats['users'])  # Join the set of users into a string

        # Get color for avg_time
        avg_time_color = get_color_for_avg_time(average_time)

        html_body += f"""
        <tr>
            <td>{no}</td>
            <td>{total_time_rounded}</td>
            <td style="color: {avg_time_color}; font-weight: {'bold' if avg_time_color != 'black' else 'normal'};">{average_time_rounded}</td>
            <td>{stats['count']}</td>
            <td>{users_list}</td>
            <td style="min-width: 2200px;">{query}</td>
        </tr>
        """
        no += 1
    
    html_body += "</table></div></body></html>"
    
    return html_body

def build_user_regex(users):
    # Escape [ and ] for CloudWatch regex
    regex_or = '|'.join(re.escape(user) for user in users)
    return regex_or

def lambda_handler(event, context):
    # Get the list of apps to process from the event input
    apps_to_process = event.get("apps", [])
    report_type = event.get("report_type", 1)  # Default to weekly if not specified
    
    if not apps_to_process:
        return {
            'statusCode': 400,
            'body': json.dumps("No apps specified in the event.")
        }
    
    if report_type not in [1, 2]:
        return {
            'statusCode': 400,
            'body': json.dumps('Invalid report_type. Use 1 for Weekly or 2 for Daily')
        }

    # Get date range based on report type
    try:
        start_time_dt, end_time_dt, period_name = get_date_range(report_type)
        print(f"Processing {period_name} report from {start_time_dt} to {end_time_dt}")
    except ValueError as e:
        return {
            'statusCode': 400,
            'body': json.dumps(str(e))
        }

    # Convert datetime objects to milliseconds for CloudWatch
    start_time = int(start_time_dt.timestamp() * 1000)
    end_time = int(end_time_dt.timestamp() * 1000)

    # Log Group
    log_group = '/aws/rds/instance/moontechnolabs/slowquery'
    
    # Initialize list to store responses for each app
    responses = []
    
    # Iterate over the selected apps in the input
    for app_input in apps_to_process:
        if app_input not in app_user_mapping:
            print(f"Invalid app: {app_input}")
            responses.append({
                'statusCode': 400,
                'app': app_input,
                'message': 'Invalid app name provided'
            })
            continue

        users_for_app = app_user_mapping[app_input]["users"]
        user_regex = build_user_regex(users_for_app)

        query = f"""
        fields @timestamp, @message
        | filter @message like /Query_time/
        | filter @message like /{user_regex}/
        | sort @timestamp desc
        """
        
        # Start the query
        start_query_response = client.start_query(
            logGroupName=log_group,
            startTime=start_time,
            endTime=end_time,
            queryString=query
        )
        
        query_id = start_query_response['queryId']
        
        # Wait for query to finish
        response = None
        while response is None or response['status'] == 'Running':
            print(f"Waiting for query to finish for {app_input} ({period_name} report)...")
            time.sleep(1)
            response = client.get_query_results(
                queryId=query_id
            )
        
        # If the query completes successfully, format and send an email
        if response['status'] == 'Complete':
            results = response['results']
            query_stats = defaultdict(lambda: {'total_time': 0, 'count': 0, 'users': set()})
            
            if results:
                # Process each result and calculate total time, count, and user
                for result in results:
                    timestamp = result[0]['value']
                    log_message = result[1]['value']
                    
                    # Extract SQL query, query time, and user
                    query, query_time, user = extract_sql_query_and_time(log_message)
                    
                    if query and user in users_for_app:
                        # Update the query stats with total time, count, and user for the selected app
                        query_stats[query]['total_time'] += query_time
                        query_stats[query]['count'] += 1
                        query_stats[query]['users'].add(user)  # Add the user to the set
                
                # Start building the email content
                html_body = format_email_content(app_input, query_stats, start_time, end_time, period_name)
                
                # Send the email via SES to multiple recipients
                email_subject = f"{app_input}: {period_name} Top 100 Query List"
                sender_email = "Moon Automation <noreply@moontechnolabs.com>"
                recipient_emails = app_user_mapping[app_input]["emails"]

                try:
                    ses_client.send_email(
                        Source=sender_email,
                        Destination={
                            'ToAddresses': recipient_emails
                        },
                        Message={
                            'Subject': {
                                'Data': email_subject
                            },
                            'Body': {
                                'Html': {
                                    'Data': html_body
                                }
                            }
                        }
                    )
                    print(f"Email sent successfully for {app_input} ({period_name} report)")
                    
                    # Format date range for response
                    if period_name == "Daily":
                        date_display = start_time_dt.strftime("%b %d, %Y")
                    else:
                        date_display = f'{start_time_dt.strftime("%b %d, %Y")} to {end_time_dt.strftime("%b %d, %Y")}'
                    
                    responses.append({
                        'statusCode': 200,
                        'app': app_input,
                        'report_type': period_name,
                        'date_range': date_display,
                        'message': f'Successfully sent {period_name.lower()} email to {recipient_emails}'
                    })
                    
                except Exception as e:
                    print(f"Failed to send email for {app_input}: {str(e)}")
                    responses.append({
                        'statusCode': 500,
                        'app': app_input,
                        'message': f"Error sending SES message: {str(e)}"
                    })
            else:
                print(f"No results found for {app_input}")
                responses.append({
                    'statusCode': 200,
                    'app': app_input,
                    'report_type': period_name,
                    'message': f'No slow queries found for {period_name.lower()} period'
                })
        
        else:
            print(f"Query failed or timed out for {app_input}")
            responses.append({
                'statusCode': 500,
                'app': app_input,
                'message': 'CloudWatch query failed or timed out'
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