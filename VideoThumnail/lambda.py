import json
import boto3
import os
import subprocess
import urllib.parse

s3_client = boto3.client('s3')

def lambda_handler(event, context):
    print(f"Event: {json.dumps(event)}")
    
    # Get S3 bucket and key from event
    bucket = event['Records'][0]['s3']['bucket']['name']
    key = urllib.parse.unquote_plus(event['Records'][0]['s3']['object']['key']).strip()
    
    # Skip if file is in thumbnail folder (avoid processing thumbnails)
    if key.startswith('thumbnail/'):
        print(f"File is in thumbnail folder, skipping: {key}")
        return {
            'statusCode': 200,
            'body': json.dumps('Skipping thumbnail folder')
        }
    
    try:
        # Get file metadata from S3 to check Content-Type
        print(f"Checking metadata for: {key}")
        metadata = s3_client.head_object(Bucket=bucket, Key=key)
        content_type = metadata.get('ContentType', '').lower()
        
        print(f"Content-Type: {content_type}")
        
        # List of video MIME types
        video_mime_types = [
            'video/mp4',
            'video/quicktime',      # .mov
            'video/x-msvideo',      # .avi
            'video/x-matroska',     # .mkv
            'video/webm',
            'video/x-flv',          # .flv
            'video/mpeg',
            'video/x-ms-wmv'        # .wmv
        ]
        
        # Check if Content-Type is a video
        if not content_type.startswith('video/'):
            print(f"Not a video file (Content-Type: {content_type}), skipping: {key}")
            return {
                'statusCode': 200,
                'body': json.dumps(f'Not a video file. Content-Type: {content_type}')
            }
        
        # Also validate with file extension as backup
        file_ext = os.path.splitext(key)[1].lower().strip()
        video_extensions = ['.mp4', '.mov', '.avi', '.mkv', '.webm', '.flv', '.mpeg', '.3gp', '.wmv']
        
        if file_ext not in video_extensions:
            print(f"Warning: Video Content-Type but unexpected extension: {file_ext}")
        
        # Get filename without extension
        filename = os.path.basename(key)
        filename_without_ext = os.path.splitext(filename)[0]
        
        # Define paths
        input_path = f"/tmp/{filename}"
        output_path = "/tmp/thumbnail.jpg"
        
        # Download video from S3
        print(f"Downloading video from S3: {bucket}/{key}")
        s3_client.download_file(bucket, key, input_path)
        
        # Generate thumbnail using FFmpeg
        print("Generating thumbnail...")
        generate_thumbnail(input_path, output_path)
        
        # Upload thumbnail to thumbnail folder
        thumbnail_key = f"thumbnail/{filename_without_ext}_thumb.jpg"
        print(f"Uploading thumbnail to: {thumbnail_key}")
        
        s3_client.upload_file(
            output_path,
            bucket,
            thumbnail_key,
            ExtraArgs={
                'ContentType': 'image/jpeg'
            }
        )
        
        print(f"Thumbnail generated successfully: {thumbnail_key}")
        
        # Cleanup
        if os.path.exists(input_path):
            os.remove(input_path)
        if os.path.exists(output_path):
            os.remove(output_path)
        
        return {
            'statusCode': 200,
            'body': json.dumps({
                'message': 'Thumbnail generated successfully',
                'videoKey': key,
                'thumbnailKey': thumbnail_key,
                'contentType': content_type,
                'videoUrl': f"https://{bucket}.s3.amazonaws.com/{key}",
                'thumbnailUrl': f"https://{bucket}.s3.amazonaws.com/{thumbnail_key}"
            })
        }
        
    except Exception as e:
        print(f"Error: {str(e)}")
        raise e

def generate_thumbnail(input_path, output_path):
    """Generate thumbnail from video using FFmpeg"""
    
    ffmpeg_cmd = [
        '/opt/bin/ffmpeg',
        '-i', input_path,
        '-ss', '00:00:01.000',    # Seek to 1 second
        '-vframes', '1',           # Extract 1 frame
        '-vf', 'scale=640:-1',     # Scale to 640px width, maintain aspect ratio
        '-q:v', '2',               # Quality (1-31, lower is better)
        '-y',                       # Overwrite output
        output_path
    ]
    
    try:
        result = subprocess.run(
            ffmpeg_cmd,
            capture_output=True,
            text=True,
            timeout=60  # 60 second timeout
        )
        
        if result.returncode != 0:
            print(f"FFmpeg stderr: {result.stderr}")
            raise Exception(f"FFmpeg failed with code {result.returncode}")
        
        if not os.path.exists(output_path):
            raise Exception("Thumbnail file was not created")
            
        print(f"Thumbnail created successfully at {output_path}")
        
    except subprocess.TimeoutExpired:
        raise Exception("FFmpeg process timed out")
    except Exception as e:
        raise Exception(f"Error generating thumbnail: {str(e)}")