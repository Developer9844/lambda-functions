import boto3
import time
from datetime import datetime

rds = boto3.client('rds')
rds_cross_region = boto3.client('rds', region_name='us-east-1')

DB_INSTANCE_ID = "mi-test"
PREFIX = "moontechnolabs-monthly-rds"
WEEKLY_PREFIX = "moontechnolabs-weekly-rds"

def lambda_handler(event, context):
    today = datetime.utcnow()
    today_str = today.strftime("%Y-%m-%d")
    snapshot_id = f"{PREFIX}-{today_str}-{int(today.timestamp())}"
    
    # Create snapshot in primary region
    snapshot_response = rds.create_db_snapshot(
        DBSnapshotIdentifier=snapshot_id,
        DBInstanceIdentifier=DB_INSTANCE_ID
    )
    snapshot_arn = snapshot_response['DBSnapshot']['DBSnapshotArn']
    print(f"Created snapshot: {snapshot_id}")
    
    # Check if today is weekly backup day
    is_weekly = today.weekday() == 0  # Monday
    
    if is_weekly:
        print("Weekly backup day - waiting for snapshot to be available...")
        
        # Wait for snapshot to be ready
        if wait_for_snapshot_available(rds, snapshot_id, max_wait_seconds=240):
            weekly_snapshot_id = f"{WEEKLY_PREFIX}-{today_str}-{int(today.timestamp())}"
            
            #Copy to cross-region
            try:
                rds_cross_region.copy_db_snapshot(
                    SourceDBSnapshotIdentifier=snapshot_arn,
                    TargetDBSnapshotIdentifier=weekly_snapshot_id,
                    KmsKeyId='alias/aws/rds',
                    CopyTags=True
                )
                print(f"Initiated cross-region copy: {weekly_snapshot_id}")
            except Exception as e:
                print(f"Error copying snapshot to cross-region: {str(e)}")
        else:
            print("Snapshot did not become available in time")
    
    # Clean up old snapshots (just refactored into function)
    cleanup_snapshots(rds, DB_INSTANCE_ID, PREFIX, keep_count=4, region="primary")
    
    # Clean up old weekly snapshots in cross-region
    cleanup_snapshots(rds_cross_region, DB_INSTANCE_ID, WEEKLY_PREFIX, keep_count=3, region="cross-region")
    
    return {
        'statusCode': 200,
        'body': f'Snapshot created: {snapshot_id}'
    }

# Wait for snapshot to be available
def wait_for_snapshot_available(rds_client, snapshot_id, max_wait_seconds=240):
    elapsed = 0
    wait_interval = 30
    
    while elapsed < max_wait_seconds:
        try:
            response = rds_client.describe_db_snapshots(
                DBSnapshotIdentifier=snapshot_id
            )
            status = response['DBSnapshots'][0]['Status']
            print(f"Snapshot status: {status}")
            
            if status == 'available':
                return True
            elif status in ['failed', 'deleted']:
                print(f"Snapshot entered {status} state")
                return False
            
            time.sleep(wait_interval)
            elapsed += wait_interval
        except Exception as e:
            print(f"Error checking snapshot status: {str(e)}")
            return False
    
    return False


def cleanup_snapshots(rds_client, db_instance_id, prefix, keep_count, region):
    try:
        # For cross-region, don't filter by DBInstanceIdentifier
        if region == "cross-region":
            snapshots = rds_client.describe_db_snapshots(
                SnapshotType='manual'  # Only manual snapshots
            )['DBSnapshots']
        else:
            snapshots = rds_client.describe_db_snapshots(
                DBInstanceIdentifier=db_instance_id
            )['DBSnapshots']
        
        filtered_snaps = [
            s for s in snapshots
            if s['DBSnapshotIdentifier'].startswith(prefix) and s['Status'] == 'available'
        ]
        
        filtered_snaps.sort(key=lambda x: x['SnapshotCreateTime'], reverse=True)
        
        for old_snap in filtered_snaps[keep_count:]:
            rds_client.delete_db_snapshot(
                DBSnapshotIdentifier=old_snap['DBSnapshotIdentifier']
            )
            print(f"Deleted old {region} snapshot: {old_snap['DBSnapshotIdentifier']}")
            
        print(f"{region} cleanup complete - keeping {len(filtered_snaps[:keep_count])} snapshots")
    except Exception as e:
        print(f"Error during {region} cleanup: {str(e)}")