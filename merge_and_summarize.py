#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import sys
import os
import json
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def merge_image_configs(artifacts_dir):
    """
    合并多个平台的 image_config.json 文件
    
    Args:
        artifacts_dir: artifacts 目录路径
    """
    merged_images = []
    
    for platform_dir in artifacts_dir.glob('data-*'):
        image_config_path = platform_dir / 'data' / 'images' / 'image_config.json'
        if not image_config_path.exists():
            image_config_path = platform_dir / 'images' / 'image_config.json'
        
        if image_config_path.exists():
            try:
                with open(image_config_path, 'r', encoding='utf-8') as f:
                    config = json.load(f)
                    if isinstance(config, list):
                        merged_images.extend(config)
                    elif isinstance(config, dict):
                        merged_images.append(config)
                print(f"已合并 {platform_dir.name} 的图片配置")
            except Exception as e:
                print(f"合并 {platform_dir.name} 图片配置失败: {str(e)}")
    
    if merged_images:
        data_dir = Path('data')
        images_dir = data_dir / 'images'
        images_dir.mkdir(parents=True, exist_ok=True)
        
        output_path = images_dir / 'image_config.json'
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(merged_images, f, ensure_ascii=False, indent=2)
        print(f"已生成合并后的图片配置: {output_path}")
    else:
        print("未找到任何图片配置文件，跳过合并")

def merge_video_configs(artifacts_dir):
    """
    合并多个平台的 video_config.json 文件
    
    Args:
        artifacts_dir: artifacts 目录路径
    """
    merged_videos = {}
    
    for platform_dir in artifacts_dir.glob('data-*'):
        video_config_path = platform_dir / 'data' / 'video' / 'video_config.json'
        if not video_config_path.exists():
            video_config_path = platform_dir / 'video' / 'video_config.json'
        
        if video_config_path.exists():
            try:
                with open(video_config_path, 'r', encoding='utf-8') as f:
                    config = json.load(f)
                    if isinstance(config, dict):
                        merged_videos.update(config)
                print(f"已合并 {platform_dir.name} 的视频配置 ({len(config)} 条记录)")
            except Exception as e:
                print(f"合并 {platform_dir.name} 视频配置失败: {str(e)}")
    
    if merged_videos:
        data_dir = Path('data')
        video_dir = data_dir / 'video'
        video_dir.mkdir(parents=True, exist_ok=True)
        
        output_path = video_dir / 'video_config.json'
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(merged_videos, f, ensure_ascii=False, indent=2)
        print(f"已生成合并后的视频配置: {output_path} (共 {len(merged_videos)} 条记录)")
    else:
        print("未找到任何视频配置文件，跳过合并")

def merge_data_directories(artifacts_dir):
    """
    合并所有平台的数据目录
    
    Args:
        artifacts_dir: artifacts 目录路径
    """
    data_dir = Path('data')
    data_dir.mkdir(parents=True, exist_ok=True)
    
    for platform_dir in artifacts_dir.glob('data-*'):
        source_data = platform_dir / 'data'
        if not source_data.exists():
            source_data = platform_dir
        
        if not source_data.exists():
            print(f"警告: {platform_dir.name} 的数据目录不存在，跳过")
            continue
        
        print(f"合并 {platform_dir.name} 的数据...")
        print(f"数据源路径: {source_data}")
        
        for item in source_data.rglob('*'):
            if item.is_file():
                relative_path = item.relative_to(source_data)
                dest_path = data_dir / relative_path
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                
                try:
                    with open(item, 'rb') as src:
                        content = src.read()
                    with open(dest_path, 'wb') as dst:
                        dst.write(content)
                except Exception as e:
                    print(f"复制文件失败 {item} -> {dest_path}: {str(e)}")

def detect_platforms_from_artifacts(artifacts_dir):
    """
    从 artifacts 目录中自动检测实际爬取的平台
    
    Args:
        artifacts_dir: artifacts 目录路径
    
    Returns:
        检测到的平台列表
    """
    detected_platforms = []
    
    if artifacts_dir.exists():
        for platform_dir in artifacts_dir.glob('data-*'):
            platform_name = platform_dir.name.replace('data-', '')
            if platform_name:
                detected_platforms.append(platform_name)
    
    return detected_platforms

def main():
    """主函数"""
    if len(sys.argv) < 3:
        print('用法: python merge_and_summarize.py <platforms> <keywords>')
        print('示例: python merge_and_summarize.py dy,bili,tavily 比亚迪')
        sys.exit(1)
    
    platforms_str = sys.argv[1]
    keywords = sys.argv[2]
    
    platforms = [p.strip() for p in platforms_str.split(',') if p.strip()]
    
    artifacts_dir = Path('artifacts')
    
    if not platforms:
        print("平台列表为空，尝试从 artifacts 目录自动检测...")
        platforms = detect_platforms_from_artifacts(artifacts_dir)
        print(f"自动检测到平台: {platforms}")
    
    print(f"合并平台: {platforms}")
    print(f"关键词: {keywords}")
    
    merge_data_directories(artifacts_dir)
    
    merge_image_configs(artifacts_dir)
    
    merge_video_configs(artifacts_dir)
    
    from run_crawler import generate_video_play_markdown, generate_config_json
    
    print("生成视频播放链接汇总...")
    generate_video_play_markdown(platforms, keywords)
    
    print("生成配置文件...")
    generate_config_json()
    
    print("合并汇总完成！")

if __name__ == '__main__':
    main()