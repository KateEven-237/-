#include "sys.h"

 
// 模式切换标志位
uint8_t mode_selection = 0;
// 页面显示的标志位
uint8_t displayFlag = 0;
// 阈值设置标志位
uint8_t thresholdFlag = 0;
// 手动模式标志位
uint8_t manualFlag = 0;

/*****************贯穿整个系统的函数 在主函数只需要调用这一个函数*/

void Mode_selection(void)
{
    // 调用执行设备函数 此函数不能删除
    Action();

     if ((isKey1) && (displayFlag == 0)) { //若按键1按下
        isKey1 = isKey2 = isKey3 = isKey4 = 0; //清除按键按下标志
        oled_Clear();
        mode_selection++;

        if (mode_selection == 1) { //手动模式下所有开关关闭
            System.Switch1 = System.Switch2 = System.Switch3 = System.Switch4 = System.Switch5 = System.Switch6 = 0;
        }
    }

    if ((isKey1) && (displayFlag != 0)) {
        displayFlag = 0;
        isKey1 = 0;
        oled_Clear();
    }

    // 标志位限位
    if (mode_selection > 2)
    {
        mode_selection = 0;
    }

    // 根据标志位判断进入哪一个模式  手动模式下不调用自动控制函数其余可以调用
    switch (mode_selection)
    {
    case 0:
        Display();//显示信息
        Automatic();//自动控制
        break;

    case 1:
				Manual();//手动模式
        break;

    case 2:
			   Automatic();//自动控制
        Threshold_Settings();//阈值设置
        break;
    }
}

/******************
功能：显示界面
参数：无
返回值：无
******************/
void Display(void)
{
 
 
	    //一个页面显示不完 按下按键2切换显示
    if (isKey2) {
        isKey2 = 0;
        displayFlag = !displayFlag;
        oled_Clear();
    }

    if (isKey3) {
        isKey3 = 0;
        oled_Clear();
        displayFlag = 2;
    }
     if (isKey4) {
        isKey4 = 0;
        oled_Clear();
        displayFlag = 3;
    }
	
	if(displayFlag == 0)
	{
		//大棚环境监测
		oled_ShowCHinese(16, 0, 0);
		oled_ShowCHinese(32, 0, 1);
		oled_ShowCHinese(48, 0, 2);
		oled_ShowCHinese(64, 0, 3);
		oled_ShowCHinese(80, 0, 4);
		oled_ShowCHinese(96, 0, 5); 
		
		//温度
		oled_ShowCHinese(0, 2, 6);
		oled_ShowCHinese(16, 2, 8);
		OLED_ShowChar(32, 2, ':', 16);
		oled_ShowNum(48, 2, SensorData.TempVal, 2, 16);		
		oled_ShowCHinese(90, 2,  9);
	 
		//湿度
		oled_ShowCHinese(0, 4, 7);
		oled_ShowCHinese(16, 4, 8);
		OLED_ShowChar(32, 4, ':', 16); 
		oled_ShowNum(48, 4, SensorData.HumiVal,2,16);	
		oled_ShowString(90, 4, "%RH", 16);
	 
		//光照
		oled_ShowCHinese(0, 6, 10);
		oled_ShowCHinese(16, 6, 11);
		OLED_ShowChar(32, 6, ':', 16); 
		oled_ShowNum(48, 6, SensorData.LightVal, 4, 16);
		oled_ShowString(90, 6, "Lux", 16);				
	}
 if(displayFlag == 1)
	{
		//大棚环境监测
		oled_ShowCHinese(16, 0, 0);
		oled_ShowCHinese(32, 0, 1);
		oled_ShowCHinese(48, 0, 2);
		oled_ShowCHinese(64, 0, 3);
		oled_ShowCHinese(80, 0, 4);
		oled_ShowCHinese(96, 0, 5); 
		
		//土壤
		oled_ShowCHinese(0, 2, 12);
		oled_ShowCHinese(16, 2, 13);
		OLED_ShowChar(32, 2, ':', 16);
		oled_ShowNum(48, 2, SensorData.SoilVal, 2, 16);		
		oled_ShowString(90, 2, "%RH", 16);
	
		//二氧化碳
		oled_ShowString(0, 4, "CO2", 16);
		OLED_ShowChar(32, 4, ':', 16);
		oled_ShowNum(48, 4, SensorData.CO2Val,4,16);	
		oled_ShowString(90, 4, "PPM", 16);		
		
 
		
		//土壤PH
		oled_ShowString(0,6,"PH",16);
		OLED_ShowChar(32,6,':',16);
		OLED_ShowFNum(48,6,SensorData.SoilPH_Val,16);
	}
  if(displayFlag == 2)
	{
		//调用显示mqtt连接状态参数
		MqttCon_Display();
	}
  if(displayFlag == 3)
	{
		//调用显示订阅主题的参数
		Topic_Display();
	}
}

/****
自动控制逻辑判断
****/

void Automatic(void)
{
		//温度高于设定的阈值时，继电器闭合打开风扇 进行降温
    if (dht11Data.temp_int > Threshold.TempMax) {
        System.Switch3 = 1;
    } else {
        System.Switch3 = 0;
    }
		
		//湿度低于设定的阈值时，继电器闭合打开加湿片 进行加湿 
    if (SensorData.HumiVal < Threshold.HumiMin) {
        System.Switch1 = 1;
    } else {
        System.Switch1 = 0;
    }

		//土壤湿度低于设定的阈值时，继电器闭合打开水泵 进行浇水
		if (SensorData.SoilVal < Threshold.SoilMin) {
        System.Switch2 = 1;
    } else {
        System.Switch2 = 0;
    }		
		
		//二氧化碳高于设定的阈值时，继电器4闭合打开风扇 进行排风  
		if (SensorData.CO2Val > Threshold.CO2Max) {
        System.Switch4 = 1;
    } else {
        System.Switch4 = 0;
    }
		
		//光照低于设定的阈值时，打开灯光进行补光，高于阈值时，关闭灯光停止补光				
    if (SensorData.LightVal < Threshold.LightMin) {
        System.Switch6 = 1;
    } else {
        System.Switch6 = 0;
    }
		
		//土壤PH高于设定的上限或低于设定的下限时，打开蜂鸣器报警		
    if (SensorData.SoilPH_Val < Threshold.SoilPH_Min || SensorData.SoilPH_Val > Threshold.SoilPH_Max) {
        System.Switch5 = 1;
    } else {
        System.Switch5 = 0;
    }
}

/****
手动模式
****/

void Manual(void)
{
    // 按下按键2选中
    if (isKey2)
    {
        isKey2 = 0;
        manualFlag++;

        // 限位
        if (manualFlag > 5)
        {
            manualFlag = 0;
        }
				
				if(manualFlag == 0 || manualFlag == 3)
				{
					oled_Clear();
				}				
				
    }

    // 调用光标显示函数
    Asterisk(manualFlag);
    // 按下按键3状态取反

    if (isKey3)
    {
			isKey3 = 0;

			switch (manualFlag)
			{
			case 0:
					System.Switch1 = !System.Switch1;
					break;

			case 1:
					System.Switch2 = !System.Switch2;
					break;

			case 2:
					System.Switch3 = !System.Switch3;
					break;
			
			case 3:
					System.Switch4 = !System.Switch4;
					break;
			
			case 4:
					System.Switch5 = !System.Switch5;
					break;
			
			case 5:
					System.Switch6 = !System.Switch6;
					break;			
			}
	}
		

	if (manualFlag < 3)
	{
			//手动模式
			oled_ShowCHinese(32, 0, 14);
			oled_ShowCHinese(48, 0, 15);
			oled_ShowCHinese(64, 0, 16);
			oled_ShowCHinese(80, 0, 17);

			//加湿器
			oled_ShowCHinese(16, 2, 20);
			oled_ShowCHinese(32, 2, 21);
			OLED_ShowChar(48, 2, ':', 16);
		
			if (System.Switch1) {
					oled_ShowCHinese(72, 2, 30);
					oled_ShowCHinese(88, 2, 31);
			} else {
					oled_ShowCHinese(72, 2, 32);
					oled_ShowCHinese(88, 2, 33);
			}
		
			//水泵
			oled_ShowCHinese(16, 4, 22);
			oled_ShowCHinese(32, 4, 23);
			OLED_ShowChar(48, 4, ':', 16);
			
			if (System.Switch2) {
					oled_ShowCHinese(72, 4, 30);
					oled_ShowCHinese(88, 4, 31);
			} else {
					oled_ShowCHinese(72, 4, 32);
					oled_ShowCHinese(88, 4, 33);
			}
			
			//降温风扇
			oled_ShowCHinese(16, 6, 18);
			oled_ShowCHinese(32, 6, 19);
			OLED_ShowChar(48, 6, ':', 16);

			if (System.Switch3) {
					oled_ShowCHinese(72, 6, 30);
					oled_ShowCHinese(88, 6, 31);
			} else {
					oled_ShowCHinese(72, 6, 32);
					oled_ShowCHinese(88, 6, 33);
			}
	}
	else
	{
			//手动模式
			oled_ShowCHinese(32, 0, 14);
			oled_ShowCHinese(48, 0, 15);
			oled_ShowCHinese(64, 0, 16);
			oled_ShowCHinese(80, 0, 17);

			//排风风扇
			oled_ShowCHinese(16, 2, 24);
			oled_ShowCHinese(32, 2, 25);
			OLED_ShowChar(48, 2, ':', 16);
		
			if (System.Switch4) {
					oled_ShowCHinese(72, 2, 30);
					oled_ShowCHinese(88, 2, 31);
			} else {
					oled_ShowCHinese(72, 2, 32);
					oled_ShowCHinese(88, 2, 33);
			}
		
			//报警
			oled_ShowCHinese(16, 4, 26);
			oled_ShowCHinese(32, 4, 27);
			OLED_ShowChar(48, 4, ':', 16);
			
			if (System.Switch5) {
					oled_ShowCHinese(72, 4, 30);
					oled_ShowCHinese(88, 4, 31);
			} else {
					oled_ShowCHinese(72, 4, 32);
					oled_ShowCHinese(88, 4, 33);
			}
			
			//灯光
			oled_ShowCHinese(16, 6, 28);
			oled_ShowCHinese(32, 6, 29);
			OLED_ShowChar(48, 6, ':', 16);

			if (System.Switch6) {
					oled_ShowCHinese(72, 6, 30);
					oled_ShowCHinese(88, 6, 31);
			} else {
					oled_ShowCHinese(72, 6, 32);
					oled_ShowCHinese(88, 6, 33);
			}
	}
}

/****
阈值设置
****/
void Threshold_Settings(void)
{
    // 按键2按下选中设置阈值
    if (isKey2)
    {
        isKey2 = 0;
        thresholdFlag++;

        // 限位标志
        if (thresholdFlag > 6)
        {
            thresholdFlag = 0;
        }

				
				if(thresholdFlag == 3 || thresholdFlag == 0)
				{
					oled_Clear();
				}				
    }

    // 调用光标显示函数
    Asterisk(thresholdFlag);

    // 按键3按下阈值加
    if (isKey3)
    {
        isKey3 = 0;

        switch (thresholdFlag)
        {
        case 0:
            Threshold.TempMax++;
            break;

        case 1:
            Threshold.HumiMin+=1;
            break;

        case 2:
            Threshold.LightMin+=10;
            break;

        case 3:
            Threshold.SoilMin+=1;
            break;

        case 4:
            Threshold.CO2Max+=10;
            break;

        case 5:
            Threshold.SoilPH_Min+=0.2;
            break;
				
        case 6:
            Threshold.SoilPH_Max+=0.2;
            break;				

        }
    }

    // 按键4按下阈值减
    if (isKey4)
    {
        isKey4 = 0;

        switch (thresholdFlag)
        {
        case 0:
            Threshold.TempMax--;
            break;

        case 1:
            Threshold.HumiMin-=1;
            break;

        case 2:
            Threshold.LightMin-=10;
            break;

        case 3:
            Threshold.SoilMin-=1;
            break;

        case 4:
            Threshold.CO2Max-=10;
            break;	

        case 5:
            Threshold.SoilPH_Min-=0.2;
            break;
				
        case 6:
            Threshold.SoilPH_Max-=0.2;
            break;					
        }
    }


    if (thresholdFlag < 3)
    {
				//阈值设置
				oled_ShowCHinese(32, 0, 34);
				oled_ShowCHinese(48, 0, 35);
				oled_ShowCHinese(64, 0, 36);
				oled_ShowCHinese(80, 0, 37);

        //温度上限
        oled_ShowCHinese(16, 2, 6);
        oled_ShowCHinese(32, 2, 8);
        oled_ShowCHinese(48, 2, 34);
        oled_ShowCHinese(64, 2, 35);
        OLED_ShowChar(80, 2, ':', 16);
        oled_ShowNum(90, 2, Threshold.TempMax, 2, 16);			
			
        //湿度下限
        oled_ShowCHinese(16, 4, 7);
        oled_ShowCHinese(32, 4, 8);
        oled_ShowCHinese(48, 4, 34);
        oled_ShowCHinese(64, 4, 35);
        OLED_ShowChar(80, 4, ':', 16);
        oled_ShowNum(90, 4, Threshold.HumiMin, 2, 16);			
			
        //光照下限
        oled_ShowCHinese(16, 6, 10);
        oled_ShowCHinese(32, 6, 11);
        oled_ShowCHinese(48, 6, 34);
        oled_ShowCHinese(64, 6, 35);
        OLED_ShowChar(80, 6, ':', 16);
        oled_ShowNum(90, 6, Threshold.LightMin, 4, 16);
    }
		else
		{
				//土壤下限
				oled_ShowCHinese(16, 0, 12);
				oled_ShowCHinese(32, 0, 13);
        oled_ShowCHinese(48, 0, 34);
        oled_ShowCHinese(64, 0, 35);			
				OLED_ShowChar(80, 0, ':', 16);
				oled_ShowNum(90, 0, Threshold.SoilMin, 2, 16);				
			
			  //CO2上限
				oled_ShowString(16,2,"CO2",16);
        oled_ShowCHinese(48, 2, 34);
        oled_ShowCHinese(64, 2, 35);
        OLED_ShowChar(80, 2, ':', 16);
        oled_ShowNum(90, 2, Threshold.CO2Max, 4, 16);	
			
				//PH下限
				oled_ShowString(16,4,"PH",16);
        oled_ShowCHinese(48, 4, 40);
        oled_ShowCHinese(64, 4, 41);
        OLED_ShowChar(80, 4, ':', 16);
        OLED_ShowFNum(90, 4, Threshold.SoilPH_Min, 16);
				
				//PH上限
				oled_ShowString(16,6,"PH",16);
        oled_ShowCHinese(48, 6, 38);
        oled_ShowCHinese(64, 6, 39);
        OLED_ShowChar(80, 6, ':', 16);
        OLED_ShowFNum(90, 6, Threshold.SoilPH_Max, 16);
		}

		
    //阈值限幅
		if (Threshold.TempMax > 99) {
				Threshold.TempMax = 99;
		}
		if (Threshold.TempMax < 1) {
				Threshold.TempMax = 1;
		}
		
		if (Threshold.HumiMin > 99) {
        Threshold.HumiMin = 99;
    }
    if (Threshold.HumiMin < 1) {
        Threshold.HumiMin = 1;
    }		
		
		if (Threshold.LightMin > 1000) {
				Threshold.LightMin = 1000;
		}
		if (Threshold.LightMin < 10) {
				Threshold.LightMin = 10;
		}
		
    if (Threshold.SoilMin > 99) {
        Threshold.SoilMin = 99;
    }
    if (Threshold.SoilMin < 1) {
        Threshold.SoilMin = 1;
    }		
		
		if (Threshold.CO2Max > 2500) {
				Threshold.CO2Max = 2500;
		}
		if (Threshold.CO2Max < 10) {
				Threshold.CO2Max = 10;
		}
		
		if (Threshold.SoilPH_Max > 14) {
				Threshold.SoilPH_Max = 14;
		}
		if (Threshold.SoilPH_Max < Threshold.SoilPH_Min) {
				Threshold.SoilPH_Max = Threshold.SoilPH_Max + 0.4;
		}
		
		if (Threshold.SoilPH_Min > Threshold.SoilPH_Max) {
				Threshold.SoilPH_Min = Threshold.SoilPH_Min - 0.4;
		}
		if (Threshold.SoilPH_Min < 0) {
				Threshold.SoilPH_Min = 0;
		}
}

/****
根据执行设备的标志位来开关执行设备
****/
void Action(void)
{
    if (System.Switch1) {
        FAN1_ON;
    } else {
        FAN1_OFF;
    }

    if (System.Switch2) {
        HUMI_ON;
    } else {
        HUMI_OFF;
    }

    if (System.Switch3) {
				PUMP_ON;
    } else {
        PUMP_OFF;
    }
		
		if (System.Switch4) {
        FAN2_ON;
    } else {
        FAN2_OFF;
    }
		
		if (System.Switch5) {
        BEEP_ON;
    } else {
        BEEP_OFF;
    }
		
		if (System.Switch6) {
        LED_ON;
    } else {
        LED_OFF;
    }
}

// 光标显示函数
void Asterisk(uint8_t A)
{
	if(mode_selection == 2)
	{
		if (A == 0 || A == 4)
    {
        oled_ShowString(16 * 0, 2 * 1, "*", 16);
    }
    else
    {
        oled_ShowString(16 * 0, 2 * 1, " ", 16);
    }

		if(A == 3)
		{
				oled_ShowString(16 * 0, 2 * 0, "*", 16);
		}
		else
		{
				oled_ShowString(16 * 0, 2 * 0, " ", 16);
		}
		
    if (A == 1 || A == 5)
    {
        oled_ShowString(16 * 0, 2 * 2, "*", 16);
    }
    else
    {
        oled_ShowString(16 * 0, 2 * 2, " ", 16);
    }

    if (A == 2 || A == 6)
    {
        oled_ShowString(16 * 0, 2 * 3, "*", 16);
    }
    else
    {
        oled_ShowString(16 * 0, 2 * 3, " ", 16);
    }
	}
	else
	{
    if (A == 0 || A == 3)
    {
        oled_ShowString(16 * 0, 2 * 1, "*", 16);
    }
    else
    {
        oled_ShowString(16 * 0, 2 * 1, " ", 16);
    }

    if (A == 1 || A == 4)
    {
        oled_ShowString(16 * 0, 2 * 2, "*", 16);
    }
    else
    {
        oled_ShowString(16 * 0, 2 * 2, " ", 16);
    }

    if (A == 2 || A == 5)
    {
        oled_ShowString(16 * 0, 2 * 3, "*", 16);
    }
    else
    {
        oled_ShowString(16 * 0, 2 * 3, " ", 16);
    }		
	}
}
