#include "sys.h"

SENSOR SensorData;//传感器结构体定义
THRESHOLD Threshold;//阈值结构体定义
SYSTEM System;//系统标志位结构体定义
static uint32_t dht11_tick = 0;    // DHT11 上次读取时刻（ms）

void Device_Init(THRESHOLD *Threshold);

int main(void)
{
    delay_init();//延时函数初始化
	  NVIC_Config(); //中断优先级配置
    BdgFlashInit();//flash初始化
    oled_Init();//oled初始化
    My_USART1();//串口1初始化
    KEY_Init();//按键初始化
    LED_Init();//LED灯初始化
    Beep_Init();//蜂鸣器初始化
    Adc_Init();//adc初始化，读取传感器值
    RELAY_Init();//继电器初始化
    DHT11_Init();//温湿度传感器初始化
    SGP30_Init();//SGP30传感器初始化
    My_USART2(); //串口2初始化 （与ESP8266通信用）波特率：115200
    WIFI_RESET_init();//ESP8266复位引脚初始化
    Ali_MsessageInit();//服务器连接相关的变量初始化
    Device_Init(&Threshold);//执行器件开关变量初始化
    oled_Clear();
    TIM2_Init(71, 999); //定时器2初始化 定时扫描按键

    /*******************************************/
    while (1) {
        ESP8266_run_handle();//连接MQTT服务器并与之通信
        /* DHT11 采样周期要求 >=1s，读得太快会返回校验失败或旧数据 */
        if (HAL_GetTick() - dht11_tick >= 1000) {
            dht11_tick = HAL_GetTick();
            DHT11_Read_TempAndHumidity(&dht11Data);//获取温湿度;
        }

        //判断数据是否有效，有效就赋值
        if (dht11Data.isvalid == 1) {
            SensorData.TempVal = dht11Data.temp_int;
            SensorData.HumiVal = dht11Data.humi_int;
        }

        SensorData.LightVal = (int)R_to_Lux(Get_Adc_Average(5, 10)); //获取光照数据
        SensorData.SoilVal = 99 - Get_Adc_Average(0, 10) / 41; //获取土壤湿度
        SGP30_Write(0x20, 0x08);
        SensorData.sgp30_dat = SGP30_Read();//读取SGP30的值
        SensorData.CO2Val = (SensorData.sgp30_dat & 0xffff0000) >> 16;
        Get_MB485_data();//获取土壤ph数据
        Mode_selection();//模式判定 （按键1选择模式）
        save_Threshold();//阈值改变时存入flash
    }
}

//执行器件开关变量初始化
void Device_Init(THRESHOLD *Threshold)
{
    System.Switch1 = 0;
    System.Switch2 = 0;
    System.Switch3 = 0;
    System.Switch4 = 0;
    System.Switch5 = 0;
    System.Switch6 = 0;
}


