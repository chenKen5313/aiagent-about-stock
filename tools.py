import requests
import json
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
import os

def get_stock_price_cn(ticker):
    """
    新浪财经 A 股实时行情接口
    :param ticker: 6 位股票代码，如 600519
    :return: 股价信息的json字符串
    """
    try:
        # 自动判断市场：6开头=沪市(sh)，0/3开头=深市(sz)
        if ticker.startswith("6"):
            code = f"sh{ticker}"
        else:
            code = f"sz{ticker}"

        # 新浪官方免费接口
        url = f"https://hq.sinajs.cn/list={code}"
        headers = {"Referer": "https://finance.sina.com/"}
        res = requests.get(url, headers=headers, timeout=5)
        res.raise_for_status()

        # 解析返回数据
        data = res.text.split('"')[1].split(',')

        # 股票没找到/停牌
        if len(data) < 3:
            return json.dumps({
                "status": "error",
                "message": f"未找到股票：{ticker}"
            }, ensure_ascii=False)

        # 字段说明
        result = {
            "name": data[0],                # 股票名称
            "ticker": ticker,               # 股票代码
            "current_price": float(data[3]),# 当前价
            "open": float(data[1]),         # 开盘价
            "last_close": float(data[2]),   # 昨收价
            "high": float(data[4]),         # 最高
            "low": float(data[5]),          # 最低
            "change_percent": round((float(data[3]) - float(data[2])) / float(data[2]) * 100, 2),
            "status": "success"
        }
        return json.dumps(result, indent=2, ensure_ascii=False)

    except Exception as e:
        return json.dumps({
            "status": "error",
            "message": f"获取失败：{str(e)}"
        }, ensure_ascii=False)

def send_email(to_email, subject, content):
    """
    发送邮件
    :param to_email: 收件人邮箱
    :param subject: 邮件主题
    :param content: 邮件内容
    :return: 邮件发送结果的json字符串
    """
    try:
        # 从环境变量获取邮件配置
        smtp_server = os.environ.get('SMTP_SERVER', 'smtp.qq.com')
        smtp_port = int(os.environ.get('SMTP_PORT', '587'))
        smtp_user = os.environ.get('SMTP_USER')
        smtp_password = os.environ.get('SMTP_PASSWORD')
        from_email = os.environ.get('FROM_EMAIL', smtp_user)

        # 检查必要的配置
        if not smtp_user or not smtp_password:
            return json.dumps({
                "status": "error",
                "message": "邮件服务未配置，请设置SMTP_USER和SMTP_PASSWORD环境变量"
            }, ensure_ascii=False)

        # 创建邮件
        msg = MIMEMultipart()
        msg['From'] = from_email
        msg['To'] = to_email
        msg['Subject'] = subject

        # 添加邮件内容
        msg.attach(MIMEText(content, 'plain', 'utf-8'))

        # 发送邮件
        with smtplib.SMTP(smtp_server, smtp_port) as server:
            server.starttls()
            server.login(smtp_user, smtp_password)
            server.send_message(msg)

        # 记录发送时间
        send_time = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

        # 返回成功信息
        result = {
            "status": "success",
            "message": "邮件发送成功",
            "to": to_email,
            "subject": subject,
            "send_time": send_time
        }
        return json.dumps(result, indent=2, ensure_ascii=False)

    except Exception as e:
        return json.dumps({
            "status": "error",
            "message": f"邮件发送失败：{str(e)}"
        }, ensure_ascii=False)