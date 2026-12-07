from django.db import models

# Create your models here.
class User(models.Model):
    id = models.AutoField("id",primary_key=True)
    username = models.CharField("用户名",max_length=255,default='')
    password = models.CharField("密码",max_length=255,default='')
    createTime = models.DateField("创建时间",auto_now_add=True)

    class Meta:
        db_table = "user"
"""知耘 AI 会话与消息模型（会话名、消息存本地，AI 推理走扣子 API）。"""


class ChatConversation(models.Model):
    id = models.AutoField(primary_key=True)
    # 归属用户（myApp_user.id）；None 表示公共/访客
    user_id = models.IntegerField("用户ID", default=0, db_index=True)
    title = models.CharField("会话标题", max_length=120, default="新对话")
    coze_conv_id = models.CharField("扣子会话ID", max_length=64, default="", db_index=True)
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True, db_index=True)

    class Meta:
        db_table = "chat_conversation"
        ordering = ["-updated_at"]

    def __str__(self):
        return "%s(%s)" % (self.title, self.id)


class ChatMessage(models.Model):
    id = models.AutoField(primary_key=True)
    conv = models.ForeignKey(ChatConversation, on_delete=models.CASCADE,
                             related_name="messages", db_index=True)
    role = models.CharField("角色", max_length=16, default="user")   # user / assistant
    content = models.TextField("内容", default="")
    image = models.CharField("图片地址", max_length=255, default="", blank=True)
    created_at = models.DateTimeField("时间", auto_now_add=True, db_index=True)

    class Meta:
        db_table = "chat_message"
        ordering = ["id"]

    def __str__(self):
        return "%s: %s" % (self.role, self.content[:20])
