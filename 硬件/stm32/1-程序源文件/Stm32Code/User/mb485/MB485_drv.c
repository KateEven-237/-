#include "main.h"
#include "MB485_drv.h"
#include "string.h"

DATA_RCV_STR  str_485_IN_rcv;       //485输入端口接收

const uint16_t crctalbeabs[] = { 
    0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401, 
    0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400 
};
 
unsigned short crc16tablefast(unsigned char *ptr, unsigned short len) 
{
    uint16_t crc = 0xffff; 
    uint16_t i;
    uint8_t ch;
 
    for (i = 0; i < len; i++) {
        ch = *ptr++;
        crc = crctalbeabs[(ch ^ crc) & 15] ^ (crc >> 4);
        crc = crctalbeabs[((ch >> 4) ^ crc) & 15] ^ (crc >> 4);
    } 
    
    return crc;
}

void MB485_usart_send(unsigned char *data, unsigned short lenth)
{
    unsigned short i;
    
    for (i = 0; i < lenth; i++)
    {
        USART_SendByte(USART1,data[i]); // 阻塞发送单字节
    }
}

/* 485寄存器读取函数（非阻塞式状态机实现） */
unsigned char Read_485_reg(unsigned char slav_addr, unsigned char cmd_type, unsigned short reg, unsigned short len, unsigned char *data)
{
    static unsigned char step = 0;         // 状态机步骤（0:发送阶段, 1:接收阶段）
    static unsigned int cmd_send_trick = 0;// 命令发送时间戳
    unsigned short crc_res;                // CRC校验计算结果
    unsigned char cmd_buff[10];            // 命令帧缓冲区
    unsigned char ret = 0;                 // 返回状态 (0:未完成, 1:成功, 2:超时)
    
    /* 状态0：命令发送阶段 */
    if (step == 0)
    {
        // 构建命令帧
        cmd_buff[0] = slav_addr;          // 从机地址
        cmd_buff[1] = cmd_type;           // 命令类型
        cmd_buff[2] = (reg>>8)&0xff;       // 寄存器地址高字节
        cmd_buff[3] = (reg)&0xff;          // 寄存器地址低字节
        cmd_buff[4] = (len>>8)&0xff;       // 数据长度高字节
        cmd_buff[5] = (len)&0xff;          // 数据长度低字节
        
        // 计算CRC16校验（前6字节）
        crc_res = crc16tablefast(cmd_buff,6);
        cmd_buff[6] = (crc_res)&0xff;      // CRC低字节
        cmd_buff[7] = (crc_res>>8)&0xff;   // CRC高字节

        // 发送命令帧（8字节）
        MB485_usart_send((uint8_t *)cmd_buff , 8);
        // 等待发送完成（保证最后字节发送完毕）
        HAL_Delay(10);
        
        // 记录发送时间戳
        cmd_send_trick = HAL_GetTick();
        // 清空接收计数器（准备接收）
        str_485_IN_rcv.rcv_cnt = 0;
        // 切换至接收状态
        step = 1;
    }
    /* 状态1：响应接收阶段 */
    else if (step == 1)
    {
        /* 响应超时检测（1秒超时） */
        if (HAL_GetTick() - cmd_send_trick >= 1000)
        {
            ret = 2;                       // 返回超时状态
            step = 0;                      // 重置状态机
        }
        /* 有效数据检测（帧间隔超时80ms且数据长度满足） */
        else if (HAL_GetTick() - str_485_IN_rcv.rcv_trick_ms >= 80 && str_485_IN_rcv.rcv_cnt >= len)
        {
            /* CRC校验（排除最后2字节CRC值） */
            crc_res = crc16tablefast(str_485_IN_rcv.buff,str_485_IN_rcv.rcv_cnt-2);
            
            /* 验证CRC（小端模式：低字节在前） */
            if (crc_res == (str_485_IN_rcv.buff[str_485_IN_rcv.rcv_cnt-1]<<8 | 
                            str_485_IN_rcv.buff[str_485_IN_rcv.rcv_cnt-2]))
            {
                // 复制有效数据（跳过从机地址/命令/错误码）
                memcpy(data, &str_485_IN_rcv.buff[3], len*2);
                ret = 1;                   // 返回成功状态
            }
            
            // 重置接收缓冲区
            str_485_IN_rcv.rcv_cnt = 0;
            step = 0;                     // 重置状态机
        }
    }
    
    return ret;  // 返回当前状态
}

typedef struct{

    unsigned char REG_RawData[30];
    
}STR_SOIL_INFO;

STR_SOIL_INFO strSOIL_info;


void Get_MB485_data(void)
{
    unsigned char read_res;
  
		read_res = Read_485_reg(1,3,0x0,1,(unsigned char *)strSOIL_info.REG_RawData);
		if (read_res == 1)
		{
				SensorData.SoilPH_Val = strSOIL_info.REG_RawData[0]*256+strSOIL_info.REG_RawData[1];
				SensorData.SoilPH_Val /= 10;
		}
}

