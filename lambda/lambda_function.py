# -*- coding: utf-8 -*-

# This sample demonstrates handling intents from an Alexa skill using the Alexa Skills Kit SDK for Python.
# Please visit https://alexa.design/cookbook for additional examples on implementing slots, dialog management,
# session persistence, api calls, and more.
# This sample is built using the handler classes approach in skill builder.
import logging
import requests
import ask_sdk_core.utils as ask_utils
from datetime import datetime, timedelta, timezone
import xml.etree.ElementTree as ET
from timezonefinder import TimezoneFinder

from ask_sdk_core.skill_builder import SkillBuilder
from ask_sdk_core.dispatch_components import AbstractRequestHandler
from ask_sdk_core.dispatch_components import AbstractExceptionHandler
from ask_sdk_core.handler_input import HandlerInput

from ask_sdk_model import Response


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

def getPostalCode(handler_input):
    deviceId = ask_utils.get_device_id(handler_input)
    accessToken = ask_utils.get_api_access_token(handler_input)
    postalCode = ""
    
    url = handler_input.request_envelope.context.system.api_endpoint + "/v1/devices/" + deviceId + "/settings/address/countryAndPostalCode" 
    header = {'Authorization': "Bearer " + accessToken}
    response = requests.get(url, headers=header)
    
    if response.status_code == 200:
        postalCode = response.json()['postalCode']
    elif response.status_code == 403:
        speak_output = "Please provide me with permissions to your address"
        return (
            handler_input.response_builder
                .speak(speak_output)
                .response
        )
    else:
        logger.error(response.json())
        speak_output = "I can't get your location right now"
        return (
            handler_input.response_builder
                .speak(speak_output)
                .response
        )

    logger.info(response.json)
    #convert postal code to longitude and latitude
    postalCode = postalCode.replace(" ", "")
    logger.log(logging.INFO, postalCode)
    return postalCode

def getCoords(postalCode, handler_input):
    longitude = 0.000
    latitude = 0.000
    if (postalCode.lower() == "k1h6m8"):
        longitude = -75.649914
        latitude = 45.387724
    elif (postalCode.lower() == "l4j5v4"):
        longitude = -79.446473
        latitude = 43.801779
    elif (postalCode.lower() == "h4w2b8"):
        latitude = 45.461476
        longitude = -73.661124
    elif (postalCode.lower() == "9381003"):
        latitude = 31.7456
        longitude = 35.2341
    elif (postalCode.lower() == "6350201"):
        latitude = 32.0849
        longitude = 34.7724
    else:
        logger.error("Unknown postal code="+postalCode)
    return (longitude, latitude)
    

def getTimes(coords, tz, handler_input):
    url = "https://www.hebcal.com/shabbat?v=1&cfg=json&geo=pos&leyning=off&latitude="
    url += str(coords[1])
    url += "&longitude="
    url += str(coords[0])
    url += "&tzid="
    url += str(tz)
    if(tz == "Asia/Jerusalem" and coords[1] < 32):
        url += "&b=40"

    # schedule reminders
    response = requests.get(url)
    if response.status_code != 200:
        logger.log(response.json())
        speak_output = "I can't get your shabbos and yom tov times right now"
        return (
            handler_input.response_builder
                .speak(speak_output)
                .response
        )
    return response

def createAlertBaseRequest(handler_input):
    url = handler_input.request_envelope.context.system.api_endpoint + "/v1/alerts/reminders"
    accessToken = ask_utils.get_api_access_token(handler_input)
    header = {'Authorization': "Bearer " + accessToken}
    header['Content-Type'] = "application/json"
    body = {}
    body['requestTime'] = datetime.now().isoformat()
    body['trigger'] = {}
    body['trigger']['type'] = "SCHEDULED_ABSOLUTE"
    body['alertInfo'] = {}
    body['alertInfo']['spokenInfo']= {}
    body['pushNotification'] ={}
    body['pushNotification']['status'] = "DISABLED"
    return (url, header, body)

def addAlert(handler_input, d, scheduledTimeFormatString, url, body, header, alertText, oldAlerts):
    body['trigger']['scheduledTime']=d.strftime(scheduledTimeFormatString)
    body['alertInfo']['spokenInfo']['content'] = []
    body['alertInfo']['spokenInfo']['content'].append({
        "locale": "en-US",
        "text": alertText,
        "ssml": "<speak>" + str(alertText) + "</speak>"
    })
    if (int(oldAlerts['totalCount']) > 0 ):
        cleanedUpBody = {}
        cleanedUpBody['pushNotification'] = body['pushNotification']
        cleanedUpBody['alertInfo'] = body['alertInfo']
        cleanedUpBody['trigger'] = {}
        cleanedUpBody['trigger']['type'] = body['trigger']['type']
        cleanedUpBody['trigger']['scheduledTime'] = body['trigger']['scheduledTime'] +".000"
        cleanedUpBody = str(cleanedUpBody)
        for alert in oldAlerts['alerts']:
            if (cleanedUpBody == alert):
                logger.info ("not adding alert" + cleanedUpBody + "because it already exists")
                return False

    result = requests.post(url, json=body, headers=header)
    if (result.status_code != 200 and result.status_code != 201):
        if (result.status_code == 403):
            speak_output = "Please provide me with permissions to set reminders"
            return (
                handler_input.response_builder
                    .speak(speak_output)
                    .response
            )
        logger.error(result.status_code)
        logger.error(result.content)
        return True
    return False

def getExistingAlerts(handler_input, url, header):
    result = requests.get(url, headers = header)
    if (result.status_code != 200 and result.status_code != 201):
        if (result.status_code == 403):
            speak_output = "Please provide me with permissions to set reminders"
            return (
                handler_input.response_builder
                    .speak(speak_output)
                    .response
            )
        logger.error(result.status_code)
        logger.error(result.content)
        return True
    return result

    
def createAlerts(handler_input, responseJson, url, header, body, oldAlerts):
    formatString = '%Y-%m-%dT%H:%M:%S%z'
    scheduledTimeFormatString = '%Y-%m-%dT%H:%M:%S'
    
    candleFailure = False
    havdallahFailure = False
    candleReminders = {
        15: "Candle lighting in 15 min",
        2: "Candle lighting in 2 min",
        0: "Candle lighting time"
    }
    
    for i in responseJson['items']:
        if i['category'] == 'candles':
            for k in candleReminders.keys():
                d = datetime.strptime(i['date'], formatString)
                d = d - timedelta(minutes=k)
                #logger.info("184: checking if d is before now " + str(d.tzinfo.tzname())+ str(d)) + " ,  " + str(datetime.now(d.tzinfo))
                if d <= datetime.now(d.tzinfo):
                    continue
                candleFailure = addAlert(handler_input, d, scheduledTimeFormatString, url, body, header, candleReminders[k], oldAlerts)
                if (not type(candleFailure) is bool):
                    return candleFailure
            
        elif i['category'] == 'havdalah':
            d = datetime.strptime(i['date'], formatString)
            # logger.info("193: checking if d is before now " + str(d.tzinfo.tzname())+ str(d)) + " ,  " + str(datetime.now(d.tzinfo))
            if d <= datetime.now(d.tzinfo):
                continue
            havdallahFailure = addAlert(handler_input, d, scheduledTimeFormatString, url, body, header, "Havdallah time", oldAlerts)
            if (not type(candleFailure) is bool):
                    return candleFailure
            
    speak_output = " "
    if candleFailure and havdallahFailure:
        speak_output = "I was unable to set a reminder for candles and havdallah"
    elif candleFailure:
        speak_output = "I was unable to set a reminder for candles"
    elif havdallahFailure:
        speak_output = "I was unable to set a reminder for havdallah"

    return (
        handler_input.response_builder
            .speak(speak_output)
            .response
    )

def removeUnusedElementsFromOldAlerts(oldAlerts):
    if (int(oldAlerts['totalCount']) > 0):
        alerts = oldAlerts['alerts']
        cleanedUpAlerts = []
        for alert in alerts:
            cleanedUpAlert = {}
            cleanedUpAlert['pushNotification'] = alert['pushNotification']
            cleanedUpAlert['alertInfo'] = alert['alertInfo']
            cleanedUpAlert['trigger'] = {}
            cleanedUpAlert['trigger']['type'] = alert['trigger']['type']
            cleanedUpAlert['trigger']['scheduledTime'] = alert['trigger']['scheduledTime']
            cleanedUpAlerts.append(str(cleanedUpAlert))
        oldAlerts['alerts'] = cleanedUpAlerts
    return oldAlerts

class getWeeklyTimesHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        # type: (HandlerInput) -> bool
        return ask_utils.is_intent_name("getTimes")(handler_input)

    def handle(self, handler_input):
        tf = TimezoneFinder()
        postalCode = ""
        tz = ""
        #get location
        postalCode = getPostalCode(handler_input)
        if (not type(postalCode is str)):
            return postalCode
        
        #get longitude and latitude
        coords = getCoords(postalCode, handler_input)
        
        #get timezone
        if (len(coords) != 2):
            return coords
        tz = tf.timezone_at(lng=coords[0], lat=coords[1])
        

        # get shabbos/yom tov times for the week
        response = getTimes(coords, tz, handler_input)
        if (str(type(response)) != "<class 'requests.models.Response'>"):
            return response
        responseJson = response.json()
        eventType = ask_utils.get_slot_value(handler_input=handler_input, slot_name="event")
        eventType = eventType.lower()
        speak_output = "I'm sorry I can't get your time right now"
        formatString = '%Y-%m-%dT%H:%M:%S%z'
        time = ""
        if (eventType in ["the dollar", "have dollar", "half dollar", "havdalah", "huvduluh", "huvdulluh", "havdallah", "huvdulluh", "shabbos out", "shubbes out", "shabbat out", "shubbut out", "shabbat over", "shabbos over"]):
            logger.info("looking for havdallah")
            for i in responseJson['items']:
                if i['category'] == 'havdalah':
                    d = datetime.strptime(i['date'], formatString)
                    #logger.info("266: checking if d is before now " + str(d.tzinfo.tzname())+ str(d) + "")
                    if d <= datetime.now(d.tzinfo):
                        continue
                    speak_output = "havdallah is on " 
                    speak_output += d.strftime("%A") + ' at <say-as interpret-as="time">' + str(int(d.strftime("%I")))+":"+d.strftime("%M%p") +"</say-as>"
                    logger.info("havdallah: " + speak_output)
                    break
        elif (eventType in ["shabbat", "shubbut", "shabbos", "shabbes"]):
            logger.info("looking for shabbos")
            for i in responseJson['items']:
                if i['category'] == 'candles':
                    d = datetime.strptime(i['date'], formatString)
                    #logger.info("279: checking if d is before now " + str(d.tzinfo.tzname())+ str(d)) + " ,  " + str(datetime.now(d.tzinfo))
                    if d <= datetime.now(d.tzinfo):
                        continue
                    if (d.isoweekday() == 5):
                        speak_output = 'shabbat comes in at <say-as interpret-as="time">'
                        speak_output += str(int(d.strftime("%I")))+":"+d.strftime("%M%p") +"</say-as>"
                        logger.info("shabbat: " + speak_output)
                        break
        elif (eventType == "candles" or eventType == "candle lighting"):
            logger.info("looking for candles")
            for i in responseJson['items']:
                if i['category'] == 'candles':
                    d = datetime.strptime(i['date'], formatString)
                    #logger.info("292: checking if d is before now " + str(d.tzinfo.tzname())+ str(d)) + " ,  " + str(datetime.now(d.tzinfo))
                    if d <= datetime.now(d.tzinfo):
                        continue
                    speak_output = "candle lighting is on "
                    speak_output += d.strftime("%A") + ' at <say-as interpret-as="time">' + str(int(d.strftime("%I")))+":"+d.strftime("%M%p") +"</say-as>"
                    logger.info("candles: " + speak_output)
                    break
        logger.info("return: " + speak_output)
        return (
            handler_input.response_builder
                .speak(speak_output)
                .response
        )


class LaunchRequestHandler(AbstractRequestHandler):
    """Handler for Skill Launch."""
    def can_handle(self, handler_input):
        # type: (HandlerInput) -> bool

        return ask_utils.is_request_type("LaunchRequest")(handler_input)

    def handle(self, handler_input):
        # type: (HandlerInput) -> Response
        tf = TimezoneFinder()
        postalCode = ""
        tz = ""
        #get location
        postalCode = getPostalCode(handler_input)
        if (not type(postalCode is str)):
            return postalCode
        
        #get longitude and latitude
        coords = getCoords(postalCode, handler_input)
        
        #get timezone
        if (len(coords) != 2):
            return coords
        tz = tf.timezone_at(lng=coords[0], lat=coords[1])
        

        # get shabbos/yom tov times for the week
        response = getTimes(coords, tz, handler_input)
        if (str(type(response)) != "<class 'requests.models.Response'>"):
            return response
        responseJson = response.json()

        (url, header, body) = createAlertBaseRequest(handler_input)

        #get pre-existing alerts
        preExistingAlerts = getExistingAlerts(handler_input, url, header)
        if (str(type(preExistingAlerts)) != "<class 'requests.models.Response'>"):
            return preExistingAlerts
        oldAlerts = preExistingAlerts.json()
        oldAlerts = removeUnusedElementsFromOldAlerts(oldAlerts)
        #Create alerts
        return createAlerts(handler_input, responseJson, url, header, body, oldAlerts)

        


class HelloWorldIntentHandler(AbstractRequestHandler):
    """Handler for Hello World Intent."""
    def can_handle(self, handler_input):
        # type: (HandlerInput) -> bool
        return ask_utils.is_intent_name("HelloWorldIntent")(handler_input)

    def handle(self, handler_input):
        # type: (HandlerInput) -> Response
        speak_output = "Hello World!"

        return (
            handler_input.response_builder
                .speak(speak_output)
                # .ask("add a reprompt if you want to keep the session open for the user to respond")
                .response
        )


class HelpIntentHandler(AbstractRequestHandler):
    """Handler for Help Intent."""
    def can_handle(self, handler_input):
        # type: (HandlerInput) -> bool
        return ask_utils.is_intent_name("AMAZON.HelpIntent")(handler_input)

    def handle(self, handler_input):
        # type: (HandlerInput) -> Response
        speak_output = "You can say hello to me! How can I help?"

        return (
            handler_input.response_builder
                .speak(speak_output)
                .ask(speak_output)
                .response
        )


class CancelOrStopIntentHandler(AbstractRequestHandler):
    """Single handler for Cancel and Stop Intent."""
    def can_handle(self, handler_input):
        # type: (HandlerInput) -> bool
        return (ask_utils.is_intent_name("AMAZON.CancelIntent")(handler_input) or
                ask_utils.is_intent_name("AMAZON.StopIntent")(handler_input))

    def handle(self, handler_input):
        # type: (HandlerInput) -> Response
        speak_output = "Goodbye!"

        return (
            handler_input.response_builder
                .speak(speak_output)
                .response
        )


class SessionEndedRequestHandler(AbstractRequestHandler):
    """Handler for Session End."""
    def can_handle(self, handler_input):
        # type: (HandlerInput) -> bool
        return ask_utils.is_request_type("SessionEndedRequest")(handler_input)

    def handle(self, handler_input):
        # type: (HandlerInput) -> Response

        # Any cleanup logic goes here.

        return handler_input.response_builder.response


class IntentReflectorHandler(AbstractRequestHandler):
    """The intent reflector is used for interaction model testing and debugging.
    It will simply repeat the intent the user said. You can create custom handlers
    for your intents by defining them above, then also adding them to the request
    handler chain below.
    """
    def can_handle(self, handler_input):
        # type: (HandlerInput) -> bool
        return ask_utils.is_request_type("IntentRequest")(handler_input)

    def handle(self, handler_input):
        # type: (HandlerInput) -> Response
        intent_name = ask_utils.get_intent_name(handler_input)
        speak_output = "You just triggered " + intent_name + "."

        return (
            handler_input.response_builder
                .speak(speak_output)
                # .ask("add a reprompt if you want to keep the session open for the user to respond")
                .response
        )


class CatchAllExceptionHandler(AbstractExceptionHandler):
    """Generic error handling to capture any syntax or routing errors. If you receive an error
    stating the request handler chain is not found, you have not implemented a handler for
    the intent being invoked or included it in the skill builder below.
    """
    def can_handle(self, handler_input, exception):
        # type: (HandlerInput, Exception) -> bool
        return True

    def handle(self, handler_input, exception):
        # type: (HandlerInput, Exception) -> Response
        logger.error(exception, exc_info=True)

        speak_output = "Sorry, I had trouble doing what you asked. Please try again."

        return (
            handler_input.response_builder
                .speak(speak_output)
                .ask(speak_output)
                .response
        )

# The SkillBuilder object acts as the entry point for your skill, routing all request and response
# payloads to the handlers above. Make sure any new handlers or interceptors you've
# defined are included below. The order matters - they're processed top to bottom.


sb = SkillBuilder()

sb.add_request_handler(getWeeklyTimesHandler())
sb.add_request_handler(LaunchRequestHandler())
sb.add_request_handler(HelloWorldIntentHandler())
sb.add_request_handler(HelpIntentHandler())
sb.add_request_handler(CancelOrStopIntentHandler())
sb.add_request_handler(SessionEndedRequestHandler())
sb.add_request_handler(IntentReflectorHandler()) # make sure IntentReflectorHandler is last so it doesn't override your custom intent handlers

sb.add_exception_handler(CatchAllExceptionHandler())

lambda_handler = sb.lambda_handler()