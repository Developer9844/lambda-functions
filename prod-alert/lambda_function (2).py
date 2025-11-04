import json
import logging
import urllib.request
import urllib.parse
import urllib.error
import base64
import os
import boto3
from datetime import datetime, timezone
from typing import List, Dict, Optional
from dataclasses import dataclass

# Configure logging
logger = logging.getLogger()
logger.setLevel(logging.INFO)

SENDER = 'Moon Automation <noreply@moontechnolabs.com>'

@dataclass
class AlarmConfig:
    alarm_name: str
    instance_id: str
    phones: List[str]
    emails: List[str]
    google_chat_url: str

@dataclass
class AlarmStatus:
    state: str
    instance_id: str
    alarm_description: str
    state_reason: str
    state_change_time: str
    metric_name: str
    namespace: str
    threshold: float
    comparison_operator: str
    region: str

class ServerMonitor:
    """Consolidated service for all operations"""
    
    def __init__(self):
        self.cloudwatch = boto3.client('cloudwatch')
        self.ec2 = boto3.client('ec2')
        self.ses = boto3.client('ses')
    
    def fetch_alarm_configurations(self) -> List[AlarmConfig]:
        """Fetch alarm configurations from Google Sheets"""
        try:
            api_url = os.environ.get('GOOGLE_SHEETS_API_URL')
            if not api_url:
                logger.error("GOOGLE_SHEETS_API_URL not found")
                return []
            
            req = urllib.request.Request(api_url)
            req.add_header('User-Agent', 'AWS Lambda Server Monitor')
            
            with urllib.request.urlopen(req, timeout=10) as response:
                if response.status != 200:
                    logger.error(f"HTTP {response.status}: {response.reason}")
                    return []
                data = json.loads(response.read().decode('utf-8'))
            
            records = [data] if isinstance(data, dict) else data
            configs = []
            
            for record in records:
                if not isinstance(record, dict):
                    continue
                    
                alarm_name = record.get('Alarm Name', '').strip()
                if not alarm_name:
                    continue
                
                config = AlarmConfig(
                    alarm_name=alarm_name,
                    instance_id=record.get('Instance ID', '').strip(),
                    phones=self._parse_contacts(record.get('Phone', '')),
                    emails=self._parse_contacts(record.get('Email', '')),
                    google_chat_url=record.get('Google Chat API URL', '').strip()
                )
                
                if config.phones or config.emails:
                    configs.append(config)
            
            logger.info(f"Found {len(configs)} alarm configurations")
            return configs
            
        except Exception as e:
            logger.error(f"Error fetching configurations: {str(e)}")
            return []
    
    def _parse_contacts(self, contact_field) -> List[str]:
        """Parse multiple contacts separated by commas"""
        if not contact_field:
            return []
        return [contact.strip() for contact in str(contact_field).strip().split(',') if contact.strip()]
    
    def _format_phone_number(self, phone: str) -> str:
        """Format phone number with +91 country code if needed"""
        clean_phone = ''.join(filter(str.isdigit, phone))
        
        if len(clean_phone) == 10:
            return f"+91{clean_phone}"
        elif len(clean_phone) == 12 and clean_phone.startswith('91'):
            return f"+{clean_phone}"
        elif phone.startswith('+'):
            return phone
        else:
            logger.warning(f"Invalid phone format: {phone}")
            return phone
    
    def get_alarm_status(self, alarm_name: str) -> Optional[AlarmStatus]:
        """Get status of specific alarm"""
        try:
            response = self.cloudwatch.describe_alarms(AlarmNames=[alarm_name])
            
            if not response.get('MetricAlarms'):
                logger.warning(f"Alarm not found: {alarm_name}")
                return None
            
            alarm = response['MetricAlarms'][0]
            
            # Extract instance ID from dimensions
            instance_id = 'Unknown'
            for dimension in alarm.get('Dimensions', []):
                if dimension['Name'] == 'InstanceId':
                    instance_id = dimension['Value']
                    break
            
            return AlarmStatus(
                state=alarm.get('StateValue', 'UNKNOWN'),
                instance_id=instance_id,
                alarm_description=alarm.get('AlarmDescription', ''),
                state_reason=alarm.get('StateReason', ''),
                state_change_time=alarm.get('StateUpdatedTimestamp', datetime.now(timezone.utc)).isoformat(),
                metric_name=alarm.get('MetricName', ''),
                namespace=alarm.get('Namespace', ''),
                threshold=alarm.get('Threshold', 0),
                comparison_operator=alarm.get('ComparisonOperator', ''),
                region=os.environ.get('AWS_REGION', 'unknown')
            )
            
        except Exception as e:
            logger.error(f"Error checking alarm {alarm_name}: {str(e)}")
            return None
    
    def reboot_instance(self, instance_id: str) -> Dict:
        """Reboot EC2 instance"""
        try:
            logger.info(f"Rebooting instance: {instance_id}")
            self.ec2.reboot_instances(InstanceIds=[instance_id])
            return {'success': True, 'instance_id': instance_id}
        except Exception as e:
            logger.error(f"Failed to reboot {instance_id}: {str(e)}")
            return {'success': False, 'instance_id': instance_id, 'error': str(e)}
    
    def send_google_chat_notification(self, config: AlarmConfig, status: AlarmStatus) -> Dict:
        """Send Google Chat notification"""
        try:
            if not config.google_chat_url:
                return {'success': False, 'error': 'No webhook URL configured'}
            
            instance_id = config.instance_id or status.instance_id
            
            message = {
                "text": f"🚨 *SERVER DOWN ALERT* 🚨\n\n"
                       f"*Alarm Name:* {config.alarm_name}\n"
                       f"*Instance ID:* {instance_id}\n"
                       f"*Metric:* {status.metric_name}\n"
                       f"*Threshold:* {status.threshold}\n"
                       f"*Time:* {status.state_change_time}\n"
                       f"*Reason:* {status.state_reason}\n"
                       f"*Region:* {status.region}\n\n"
                       f"Emergency response initiated. Team members are being contacted."
            }
            
            data = json.dumps(message).encode('utf-8')
            req = urllib.request.Request(config.google_chat_url, data=data, method='POST')
            req.add_header('Content-Type', 'application/json')
            
            with urllib.request.urlopen(req, timeout=10) as response:
                if response.status == 200:
                    logger.info(f"Google Chat notification sent for {config.alarm_name}")
                    return {'success': True}
                else:
                    logger.error(f"Google Chat failed: HTTP {response.status}")
                    return {'success': False, 'error': f'HTTP {response.status}'}
                    
        except Exception as e:
            logger.error(f"Google Chat error: {str(e)}")
            return {'success': False, 'error': str(e)}
    
    def send_bulk_email_notifications(self, configs: List[AlarmConfig], statuses: List[AlarmStatus]) -> Dict:
        """Send bulk email notifications for all alarms in ALARM state"""
        try:
            # Collect all unique email addresses and alarm details
            all_emails = set()
            alarm_details = []
            
            for config, status in zip(configs, statuses):
                instance_id = config.instance_id or status.instance_id
                all_emails.update(config.emails)
                alarm_details.append({
                    'alarm_name': config.alarm_name,
                    'instance_id': instance_id,
                    'metric_name': status.metric_name,
                    'threshold': status.threshold,
                    'state_reason': status.state_reason,
                    'state_change_time': status.state_change_time,
                    'region': status.region
                })
            
            if not all_emails:
                return {'success': False, 'error': 'No email addresses found'}
            
            # Create and send consolidated email
            subject = f"URGENT: {len(alarm_details)} Server Instance(s) DOWN - Immediate Action Required"
            message = self._create_bulk_email_message(alarm_details)
            
            response = self.ses.send_email(
                Source=SENDER,
                Destination={'ToAddresses': list(all_emails)},
                Message={
                    'Subject': {'Data': subject, 'Charset': 'UTF-8'},
                    'Body': {
                        'Text': {'Data': message, 'Charset': 'UTF-8'},
                        'Html': {'Data': message.replace('\n', '<br>'), 'Charset': 'UTF-8'}
                    }
                }
            )
            
            logger.info(f"Bulk email sent to {len(all_emails)} recipients")
            return {
                'success': True,
                'emails_sent': len(all_emails),
                'message_id': response['MessageId'],
                'recipients': list(all_emails)
            }
            
        except Exception as e:
            logger.error(f"Bulk email failed: {str(e)}")
            return {'success': False, 'error': str(e)}
    
    def send_bulk_twilio_notifications(self, configs: List[AlarmConfig], statuses: List[AlarmStatus]) -> Dict:
        """Send bulk Twilio calls for all alarms in ALARM state"""
        try:
            account_sid = os.environ.get('TWILIO_ACCOUNT_SID')
            auth_token = os.environ.get('TWILIO_AUTH_TOKEN')
            from_number = os.environ.get('TWILIO_FROM_NUMBER')
            
            if not all([account_sid, auth_token, from_number]):
                logger.warning("Missing Twilio credentials - skipping phone calls")
                return {'success': False, 'error': 'Missing Twilio credentials'}
            
            call_results = []
            
            for config, status in zip(configs, statuses):
                if not config.phones:
                    continue
                    
                # Create personalized message for each alarm
                message = f"Hello, Server {config.alarm_name} currently down and requires immediate attention. An automatic reboot has been initiated. Please check your monitoring dashboard immediately."
                
                # Make calls to all phone numbers for this alarm
                for phone in config.phones:
                    formatted_phone = self._format_phone_number(phone)
                    call_result = self._make_twilio_call(formatted_phone, message, account_sid, auth_token, from_number)
                    call_results.append(call_result)
            
            if not call_results:
                return {'success': False, 'error': 'No phone numbers found'}
            
            successful_calls = sum(1 for result in call_results if result.get('success', False))
            logger.info(f"Twilio calls completed: {successful_calls}/{len(call_results)} successful")
            
            return {
                'success': successful_calls > 0,
                'calls_made': len(call_results),
                'successful_calls': successful_calls,
                'call_results': call_results
            }
            
        except Exception as e:
            logger.error(f"Bulk Twilio calls failed: {str(e)}")
            return {'success': False, 'error': str(e)}
    
    def _make_twilio_call(self, to_number: str, message: str, account_sid: str, auth_token: str, from_number: str) -> Dict:
        """Make individual Twilio call"""
        try:
            url = f"https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Calls.json"
            
            twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say voice="alice" rate="medium">{message}</Say>
    <Pause length="2"/>
    <Say voice="alice" rate="medium">Press any key to acknowledge this alert, or hang up to end the call.</Say>
    <Gather input="dtmf" timeout="10" numDigits="1">
        <Say voice="alice">Thank you for acknowledging the alert. Goodbye.</Say>
    </Gather>
</Response>"""
            
            data = {
                'To': to_number,
                'From': from_number,
                'Twiml': twiml,
            }
            
            encoded_data = urllib.parse.urlencode(data).encode('utf-8')
            request = urllib.request.Request(url, data=encoded_data, method='POST')
            
            auth_string = f"{account_sid}:{auth_token}"
            auth_b64 = base64.b64encode(auth_string.encode('ascii')).decode('ascii')
            request.add_header('Authorization', f'Basic {auth_b64}')
            request.add_header('Content-Type', 'application/x-www-form-urlencoded')
            
            with urllib.request.urlopen(request, timeout=30) as response:
                response_data = response.read().decode('utf-8')
                
                if response.status == 201:
                    logger.info(f"Call initiated to {to_number}")
                    try:
                        response_json = json.loads(response_data) if response_data.startswith('{') else {}
                        call_sid = response_json.get('sid', 'unknown')
                    except:
                        call_sid = 'unknown'
                    
                    return {
                        'success': True,
                        'phone': to_number,
                        'call_sid': call_sid,
                        'message': 'Call initiated successfully'
                    }
                else:
                    logger.error(f"Twilio API error for {to_number}: HTTP {response.status}")
                    return {
                        'success': False,
                        'phone': to_number,
                        'error': f'HTTP {response.status}'
                    }
                    
        except urllib.error.HTTPError as e:
            logger.error(f"HTTP error calling {to_number}: {e.code}")
            return {
                'success': False,
                'phone': to_number,
                'error': f'HTTP {e.code}'
            }
        except Exception as e:
            logger.error(f"Error calling {to_number}: {str(e)}")
            return {
                'success': False,
                'phone': to_number,
                'error': f'Unexpected error: {str(e)}'
            }
    
    def _create_bulk_email_message(self, alarm_details: List[Dict]) -> str:
        """Create consolidated email message for multiple alarms"""
        header = f"""URGENT: Multiple Server Down Alert - {len(alarm_details)} Instance(s) Affected

This is a consolidated alert for multiple servers that are currently down and require immediate attention.

AFFECTED SERVERS:
{"=" * 50}"""
        
        server_details = ""
        for i, alarm in enumerate(alarm_details, 1):
            server_details += f"""

Server #{i}:
- Instance ID: {alarm['instance_id']}
- Alarm Name: {alarm['alarm_name']}
- Metric: {alarm['metric_name']}
- Threshold: {alarm['threshold']}
- Alert Time: {alarm['state_change_time']}
- Region: {alarm['region']}
- Reason: {alarm['state_reason']}"""
        
        footer = f"""

ACTIONS TAKEN:
- Emergency contacts notified via this consolidated email
- Automatic instance reboots initiated for all affected servers
- Google Chat notifications sent to respective channels
- Phone calls initiated via Twilio

IMMEDIATE ACTIONS REQUIRED:
1. Check AWS Console immediately for all affected instances
2. Verify if reboots resolved the issues
3. Investigate root causes for persistent problems
4. Update team on resolution status

Total Affected Instances: {len(alarm_details)}
Alert Generated: {datetime.now(timezone.utc).isoformat()}

This is an automated alert from your AWS CloudWatch monitoring system."""
        
        return (header + server_details + footer).strip()
    
    def process_alarms(self) -> Dict:
        """Main processing method"""
        try:
            # Get alarm configurations
            alarm_configs = self.fetch_alarm_configurations()
            
            if not alarm_configs:
                logger.info("No alarm configurations found")
                return self._create_response([], 0, 0)
            
            logger.info(f"Processing {len(alarm_configs)} alarm configurations")
            
            # Check CloudWatch status for each alarm
            alarms_in_alarm_state = []
            alarm_statuses_in_alarm = []
            
            for config in alarm_configs:
                alarm_status = self.get_alarm_status(config.alarm_name)
                
                if not alarm_status:
                    logger.warning(f"Skipping {config.alarm_name} - not found in CloudWatch")
                    continue
                
                if alarm_status.state != 'ALARM':
                    continue
                
                logger.info(f"Processing ALARM state for: {config.alarm_name}")
                alarms_in_alarm_state.append(config)
                alarm_statuses_in_alarm.append(alarm_status)
            
            if not alarms_in_alarm_state:
                logger.info("No alarms currently in ALARM state")
                return self._create_response(alarm_configs, 0, 0)
            
            # Process notifications and reboots
            results = self._process_alarm_notifications(alarms_in_alarm_state, alarm_statuses_in_alarm)
            
            return self._create_response(alarm_configs, len(alarms_in_alarm_state), len(results['successful_notifications']))
            
        except Exception as e:
            logger.error(f"Error in process_alarms: {str(e)}")
            raise
    
    def _process_alarm_notifications(self, configs: List[AlarmConfig], statuses: List[AlarmStatus]) -> Dict:
        """Process notifications and reboots for alarms in ALARM state"""
        results = {
            'successful_notifications': [],
            'failed_notifications': [],
            'reboot_results': [],
            'email_result': None,
            'twilio_result': None
        }
        
        # Send individual Google Chat notifications
        for config, status in zip(configs, statuses):
            gchat_result = self.send_google_chat_notification(config, status)
            
            if gchat_result['success']:
                results['successful_notifications'].append(config.alarm_name)
            else:
                results['failed_notifications'].append({
                    'alarm_name': config.alarm_name,
                    'error': gchat_result.get('error', 'Unknown error')
                })
        
        # Send bulk email notification
        results['email_result'] = self.send_bulk_email_notifications(configs, statuses)
        
        # Send bulk Twilio calls
        results['twilio_result'] = self.send_bulk_twilio_notifications(configs, statuses)
        
        # Reboot instances
        unique_instances = set()
        for config, status in zip(configs, statuses):
            instance_id = config.instance_id or status.instance_id
            if instance_id and instance_id != 'Unknown':
                unique_instances.add(instance_id)
        
        for instance_id in unique_instances:
            reboot_result = self.reboot_instance(instance_id)
            results['reboot_results'].append(reboot_result)
        
        return results
    
    def _create_response(self, total_configs: List[AlarmConfig], alarms_in_alarm_state: int, successful_notifications: int) -> Dict:
        """Create standardized response"""
        return {
            'statusCode': 200,
            'body': json.dumps({
                'message': 'Sheet-based alarm check completed successfully',
                'alarms_checked': len(total_configs),
                'alarms_in_alarm_state': alarms_in_alarm_state,
                'successful_notifications': successful_notifications,
                'timestamp': datetime.now(timezone.utc).isoformat()
            })
        }

def lambda_handler(event, context):
    """Main Lambda handler - runs every 5 minutes to check alarm status"""
    try:
        logger.info("Starting sheet-based alarm check...")
        
        monitor = ServerMonitor()
        result = monitor.process_alarms()
        
        logger.info("Alarm processing completed successfully")
        return result
        
    except Exception as e:
        logger.error(f"Error in lambda_handler: {str(e)}")
        return {
            'statusCode': 500,
            'body': json.dumps({'error': str(e)})
        }