#!/usr/bin/python3
# 
# This version reads json from Envoy then publishes the json to mqtt broker
#
# Version 1.0 1st September 2021 - Initial release
# Version 1.1 7th November 2021 - Include date/time to output for checking 
# Version 1.2 6th April 2022 - tidy up some comments
# Version 1.3 7th April 2022 - converted to work as a Home Assistant Addon
# 
#Version 1.4 17th July 2023 - converted to work with V7 firmware by https://github.com/helderfmf
#
# Ian Mills
# vk2him@gmail.com
#


import json
import urllib3
import requests
from requests.auth import HTTPDigestAuth
import threading
import pprint
from datetime import datetime
import time
import xml.etree.ElementTree as ET
#disable warnings of self signed certificate https
urllib3.disable_warnings()
import paho.mqtt.client as mqtt
 
pp = pprint.PrettyPrinter()
import xml.etree.ElementTree as ET
import hashlib
import os
import sys
import queue
import base64
session = requests.Session()


# Settings come from environment variables, then data/options.json (optional).
options_file = os.environ.get("OPTIONS_FILE", "data/options.json")
if os.path.exists(options_file):
    with open(options_file, "r") as f:
        option_dict = json.load(f)
else:
    option_dict = {}


def get_option(key, default=None):
    return os.environ.get(key, option_dict.get(key, default))


def get_bool_option(key, default=False):
    value = get_option(key, default)
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() == "true"

def get_float_option(key, default):
    value = get_option(key, default)
    try:
        return float(value)
    except (TypeError, ValueError):
        print(f'Invalid value for {key}: using default {default}')
        return float(default)
##

class _Timestamp:
    """Formats the current time on every use.

    This used to be a plain string built once at import, so every log line
    carried the time the add-on started instead of when the event happened.
    """

    def __str__(self):
        return datetime.now().strftime("%d/%m/%Y %H:%M:%S")


dt_string = _Timestamp()
#print ("date =", dt_string)

#
##### Settings Start here
#
# I use the Home Assistant Mosquito broker add-on but you can use an external one if needed
# python

MQTT_HOST = get_option("MQTT_HOST")  # Note - if issues connecting, use FQDN for broker IP instead of hassio.local
MQTT_PORT = int(get_option("MQTT_PORT", 1883))
MQTT_TOPIC = get_option("MQTT_TOPIC", "envoy/json")  # Note - if you change this topic, you'll need to also change the value_templates in configuration.yaml
MQTT_USER = get_option("MQTT_USER")     # As described in the Documentation for the HA Mosquito broker add-on, the MQTT user/password are the user setup for mqtt
MQTT_PASSWORD = get_option("MQTT_PASSWORD")    # If you use an external broker, use those details instead
ENVOY_HOST = get_option("ENVOY_HOST", "envoy.local")  # ** Enter envoy-s IP. Note - use FQDN and not envoy.local if issues connecting
ENVOY_USE_HTTPS= get_bool_option("ENVOY_USE_HTTPS")
ENVOY_USER= get_option("ENVOY_USER")
ENVOY_USER_PASS= get_option("ENVOY_USER_PASS")
USE_FREEDS= get_bool_option("USE_FREEDS")
BATTERY_INSTALLED= get_bool_option("BATTERY_INSTALLED")
DEBUG= get_bool_option("DEBUG")
MQTT_TOPIC_FREEDS = "Inverter/GridWatts"
RETRY_DELAY = get_float_option("RETRY_DELAY", 0)
# Per-microinverter data (firmware 7 and 8): polled on its own thread and
# published as one retained JSON document.
INVERTERS = get_bool_option("INVERTERS")
INVERTERS_INTERVAL = max(get_float_option("INVERTERS_INTERVAL", 60), 10)
INVERTERS_TOPIC = get_option("INVERTERS_TOPIC") or MQTT_TOPIC.rstrip("/") + "/inverters"
# Production on/off switch (firmware 7 and 8). The Envoy only accepts this from
# an installer token, so it needs an Enlighten installer account; the feature
# is off unless both are set. Owner-token polling is not affected.
ENVOY_INSTALLER_USER = get_option("ENVOY_INSTALLER_USER")
ENVOY_INSTALLER_PASS = get_option("ENVOY_INSTALLER_PASS")
PRODUCTION_SWITCH = bool(ENVOY_INSTALLER_USER and ENVOY_INSTALLER_PASS)
PRODUCTION_TOPIC = get_option("PRODUCTION_TOPIC") or MQTT_TOPIC.rstrip("/") + "/production"
PRODUCTION_COMMAND_TOPIC = PRODUCTION_TOPIC + "/set"
PRODUCTION_AVAILABILITY_TOPIC = PRODUCTION_TOPIC + "/available"
PRODUCTION_INTERVAL = max(get_float_option("PRODUCTION_INTERVAL", 60), 10)
MQTT_DISCOVERY = get_bool_option("MQTT_DISCOVERY", True)
DISCOVERY_PREFIX = get_option("DISCOVERY_PREFIX") or "homeassistant"
####  End Settings - no changes after this line

#Password generator
userName = b'installer'
DEFAULT_REALM = b'enphaseenergy.com'
gSerialNumber = None
tokenfile = 'data/token.txt'
####  End Settings - no changes after this line

#json validator
def is_json_valid(json_data):
    if isinstance(json_data, bytes):
        json_data = json_data.decode('utf-8', errors='replace')
    try:
        json.loads(json_data)
    except ValueError as e:
        return False
    return True

# Get info
ENVOY_SCHEME = None  # resolved by fetch_envoy_info(): 'http' or 'https'


def fetch_envoy_info(host, use_https, attempts=12, wait=5, timeout=5):
    """Fetch /info from the Envoy, retrying and auto-detecting the scheme.

    A single failed connection must not kill the add-on: straight after a Home
    Assistant restart the network path to the Envoy may not be up yet. Firmware
    D8.3.5286 and later also dropped the plain HTTP endpoints, so a wrong
    ENVOY_USE_HTTPS setting must not be fatal either - the other scheme is
    tried and, if it works, logged as the value to set.
    """
    preferred = 'https' if use_https else 'http'
    fallback = 'http' if use_https else 'https'
    for attempt in range(1, attempts + 1):
        for scheme in (preferred, fallback):
            url = '%s://%s/info' % (scheme, host)
            try:
                response = session.get(url, timeout=timeout, verify=False)
            except requests.exceptions.RequestException as err:
                print(dt_string, 'Cannot reach Envoy at', url,
                      '(attempt %d of %d): %s' % (attempt, attempts, err))
                continue
            if response.status_code != 200:
                print(dt_string, 'Envoy /info returned', response.status_code, 'from', url)
                continue
            if scheme != preferred:
                print(dt_string, 'Envoy only answers on', scheme, '- set ENVOY_USE_HTTPS to',
                      'true' if scheme == 'https' else 'false', 'to skip this probe')
            return response, url, scheme
        if attempt < attempts:
            time.sleep(wait)
    return None, None, None


response_info, url_info, ENVOY_SCHEME = fetch_envoy_info(ENVOY_HOST, ENVOY_USE_HTTPS)
if response_info is None:
    print(dt_string, 'Giving up on the Envoy - check ENVOY_HOST, that it is powered on,'
          ' and whether it requires ENVOY_USE_HTTPS')
    sys.exit(1)
print(dt_string, 'Using', ENVOY_SCHEME, 'for the Envoy at', ENVOY_HOST)

serialNumber = []
version = []
try:
    root = ET.fromstring(response_info.content)
    serialNumber = [child.text for child in root.iter('sn')]
    version = [child.text for child in root.iter('software')]
except ET.ParseError as err:
    print(dt_string, 'Cannot decode /info from', url_info, ':', err)

if len(serialNumber) != 0:
    serialNumber = serialNumber[0]
    print(dt_string,'Serial number:', serialNumber)
else:
    print (dt_string,'Cannot decode serial number did not got valid XML for <sn> from ', url_info)
    print (dt_string,'Response content:', response_info.content)
    sys.exit(1)

envoy_version = None
if len(version) != 0:
    if version[0].count('D7.') == 1:
        print (dt_string,'Detected FW version 7')
        envoy_version=7
    elif version[0].count('D8.') == 1:
        print (dt_string,'Detected Firmware version D8')
        envoy_version=8
    elif version[0].count('R5.') == 1:
        print (dt_string,'Detected Firmware version R5')
        envoy_version=5
    elif version[0].count('D5.') == 1:
        print (dt_string,'Detected Firmware version D5')
        envoy_version=5
    else:
        print (dt_string,'Cannot match firmware version, got ', version)
else:
    print (dt_string,'Cannot decode firmware version, did not got valid XML for <software> from ', url_info)
    print (dt_string,'Response content:', response_info.content)

if envoy_version is None:
    print (dt_string,'Cannot determine the Envoy firmware version, will not start')
    sys.exit(1)

if envoy_version != 5 and (not ENVOY_USER or not ENVOY_USER_PASS):
    print (dt_string,'Firmware', envoy_version, 'needs ENVOY_USER and ENVOY_USER_PASS to generate a token')
    sys.exit(1)

if USE_FREEDS:
    print (dt_string,'FREEDS is active, using topic:', MQTT_TOPIC_FREEDS)
else:
    print (dt_string,'FREEDS is inactive')

#Token generator
def token_gen(token):
    if token is None or token=='':
        print(dt_string,'Generating new token')
        data = {'user[email]': ENVOY_USER, 'user[password]': ENVOY_USER_PASS}
        if DEBUG: print(dt_string, 'Token data:', data)
        response = requests.post('https://enlighten.enphaseenergy.com/login/login.json?', data=data)
        if response.status_code != 200:
            print(dt_string,'Failed connect to https://enlighten.enphaseenergy.com/login/login.json? to generate token part 1 got', response, ' using this info', data )
        else:
            if DEBUG: print(dt_string, 'Token response', response.text)
            response_data = json.loads(response.text)
            data = {'session_id': response_data['session_id'], 'serial_num': serialNumber, 'username': ENVOY_USER}
            response = requests.post('https://entrez.enphaseenergy.com/tokens', json=data)
            if response.status_code != 200:
                print(dt_string,'Failed connect to https://entrez.enphaseenergy.com/tokens to generate token part 2 got', response, ' using this info', data )
            else:
                print(dt_string,'Token generated', response.text)
                with open(tokenfile, 'w') as f:
                    f.write(response.text)
                return response.text
    else:
        return token

#cache token
if envoy_version != 5:
    if not os.path.exists(tokenfile):
        with open(tokenfile, 'w') as f:
            f.write('')

    with open(tokenfile, 'r') as f:
        try:
            ENVOY_TOKEN = f.read()
            if ENVOY_TOKEN:
                print (dt_string, 'Read token from file',tokenfile,': ',ENVOY_TOKEN)
                pass
            else:
                print (dt_string, 'No token in file:', tokenfile)
                ENVOY_TOKEN=token_gen(None)
                pass
        except Exception as e:
            print(e)

# The callback for when the client receives a CONNACK response from the server.
    # Subscribing after on_connect() means that if the connection is lost
    # the subscription will be renewed when reconnecting.
    #The parameter rc is an integer giving the return code:
    #0: Success
    #1: Refused – unacceptable protocol version
    #2: Refused – identifier rejected
    #3: Refused – server unavailable
    #4: Refused – bad user name or password (MQTT v3.1 broker only)
    #5: Refused – not authorised (MQTT v3.1 broker only

def on_connect(client, userdata, flags, rc):
    """
    Handle connections (or failures) to the broker.
    This is called after the client has received a CONNACK message
    from the broker in response to calling connect().
    The parameter rc is an integer giving the return code:
    0: Success
    1: Refused . unacceptable protocol version
    2: Refused . identifier rejected
    3: Refused . server unavailable
    4: Refused . bad user name or password (MQTT v3.1 broker only)
    5: Refused . not authorised (MQTT v3.1 broker only)
    """
    if rc == 0:
        print(dt_string,"Connected to %s:%s" % (MQTT_HOST, MQTT_PORT))
        # Subscribe to our incoming topic
        client.subscribe(MQTT_TOPIC)
        print(dt_string,'Subscribed to MQTT_TOPIC:', "{0}".format(MQTT_TOPIC))
        if INVERTERS and not inverter_cache.data:
            client.subscribe(INVERTERS_TOPIC)
        if PRODUCTION_SWITCH:
            client.subscribe(PRODUCTION_COMMAND_TOPIC)
            publish_production_discovery()
    elif rc == 1:
        print(dt_string," Connection refused - unacceptable protocol version")
    elif rc == 2:
        print(dt_string," Connection refused - identifier rejected")
    elif rc == 3:
        print(dt_string," Connection refused - server unavailable")
    elif rc == 4:
        print(dt_string," Connection refused - bad user name or password")
    elif rc == 5:
        print(dt_string," Connection refused - not authorised")
    else:
        print(dt_string," Connection failed - result code %d" % (rc))

def on_publish(client, userdata, mid) :
    print("mid: {0}".format(str(mid)))

def on_disconnect(client, userdata, rc) :
    print("Disconnect returned:")
    print("client: {0}".format(str(client)))
    print("userdata: {0}".format(str(userdata)))
    print("result: {0}".format(str(rc)))

def on_log(client, userdata, level, buf) :
    print("{0}".format(buf))

def on_message(client, userdata, msg):
    """Seed the inverter cache from our own retained message after a restart."""
    if msg.topic == INVERTERS_TOPIC and not inverter_cache.seeded.is_set():
        inverter_cache.seed(msg.payload)
        client.unsubscribe(INVERTERS_TOPIC)
    elif msg.topic == PRODUCTION_COMMAND_TOPIC and PRODUCTION_SWITCH:
        if msg.retain:
            # A retained command would be replayed on every restart.
            print(dt_string, 'Ignoring retained production command on', msg.topic)
            return
        command = msg.payload.decode('utf-8', errors='replace').strip().upper()
        if command in ('ON', 'OFF'):
            production_commands.put(command)
        else:
            print(dt_string, 'Ignoring production command', repr(command), '- expected ON or OFF')


production_commands = queue.Queue()


def publish_production_discovery():
    """Announce the production switch to Home Assistant (MQTT discovery)."""
    if not MQTT_DISCOVERY:
        return
    config = {
        'name': 'PV production',
        'unique_id': 'envoy_%s_production_mqtt' % serialNumber,
        'object_id': 'envoy_%s_production_mqtt' % serialNumber,
        'icon': 'mdi:solar-power',
        'state_topic': PRODUCTION_TOPIC,
        'command_topic': PRODUCTION_COMMAND_TOPIC,
        'availability_topic': PRODUCTION_AVAILABILITY_TOPIC,
        'payload_on': 'ON',
        'payload_off': 'OFF',
        'device': {
            'identifiers': ['envoy_mqtt_%s' % serialNumber],
            'name': 'Envoy %s (MQTT)' % serialNumber,
            'manufacturer': 'Enphase',
            'serial_number': serialNumber,
        },
    }
    client.publish('%s/switch/envoy_%s/production/config' % (DISCOVERY_PREFIX, serialNumber),
                   json.dumps(config), qos=1, retain=True)


class InverterCache:
    """Last known values per microinverter.

    The Envoy's /ivp/pdm/device_data does not always list every micro (some
    drop out for a while), so each serial keeps its last values and every
    publish carries all known micros. Lifetime counters therefore never go
    backwards when a micro is missing - they freeze and catch up later.
    """

    def __init__(self):
        self.lock = threading.Lock()
        self.data = {}
        self.seeded = threading.Event()

    def seed(self, payload):
        try:
            stored = json.loads(payload).get('inverters', {})
        except (ValueError, AttributeError):
            return
        with self.lock:
            for sn, values in stored.items():
                if isinstance(values, dict):
                    self.data.setdefault(sn, values)
        print(dt_string, 'Restored', len(stored), 'microinverters from retained', INVERTERS_TOPIC)
        self.seeded.set()

    def update(self, sn, values):
        with self.lock:
            self.data.setdefault(sn, {}).update(values)

    def snapshot(self):
        with self.lock:
            return {sn: dict(v) for sn, v in sorted(self.data.items())}


inverter_cache = InverterCache()

client               = mqtt.Client()
client.on_connect    = on_connect
client.on_message    = on_message
#client.on_publish    = on_publish
client.on_disconnect = on_disconnect
# Uncomment to enable debug messages
#client.on_log       = on_log
client.username_pw_set(MQTT_USER, MQTT_PASSWORD)
if PRODUCTION_SWITCH:
    client.will_set(PRODUCTION_AVAILABILITY_TOPIC, 'offline', qos=1, retain=True)
if DEBUG: print(dt_string, 'Will wait for mqtt connect')
client.connect(MQTT_HOST,int(MQTT_PORT), 30)
if DEBUG: print(dt_string, 'Finished waiting for mqtt connect')
client.loop_start()

## Generation of Envoy password based on serial number, copy from https://github.com/sarnau/EnphaseEnergy/passwordCalc.py
## Credits to Markus Fritze https://github.com/sarnau/EnphaseEnergy
def emupwGetPasswdForSn(serialNumber, userName, realm):
    if serialNumber == None or userName == None:
        return None
    if realm == None:
        realm = DEFAULT_REALM
    return hashlib.md5(b'[e]' + userName + b'@' + realm + b'#' + serialNumber + b' EnPhAsE eNeRgY ').hexdigest()

def emupwGetPasswd(userName,realm):
    global gSerialNumber
    if gSerialNumber:
        return emupwGetPasswdForSn(gSerialNumber, userName, realm);
    return None;

def emupwGetPublicPasswd(serialNumber, userName, realm, expiryTimestamp=0):
    if expiryTimestamp==0:
        expiryTimestamp = int(time.time());
    return hashlib.md5(userName + b'@' + realm + b'#' + serialNumber + b'%d' % expiryTimestamp).hexdigest()

def emupwGetMobilePasswd(serialNumber,userName,realm=None):
    global gSerialNumber
    gSerialNumber = serialNumber
    digest = emupwGetPasswdForSn(serialNumber,userName,realm)
    countZero = digest.count('0')
    countOne = digest.count('1')
    password = ''
    for cc in digest[::-1][:8]:
        if countZero == 3 or countZero == 6 or countZero == 9:
            countZero = countZero -1
        if countZero > 20:
            countZero = 20
        if countZero < 0:
            countZero = 0
        if countOne == 9 or countOne == 15:
            countOne = countOne -1
        if countOne > 26:
            countOne = 26
        if countOne < 0:
            countOne = 0
        if cc == '0':
            password += chr(ord('f') + countZero)
            countZero = countZero - 1
        elif cc == '1':
            password += chr(ord('@') + countOne)
            countOne = countOne -1
        else:
            password += cc
    return password

def scrape_stream_production():
    poll_interval = get_float_option("POLL_INTERVAL", 1)
    global ENVOY_TOKEN
    ENVOY_TOKEN=token_gen(ENVOY_TOKEN)
    while True:
        delay = max(RETRY_DELAY, 1)  # floor the error retry at 1s; poll_interval on success
        try:
            url = '%s://%s/production.json' % (ENVOY_SCHEME, ENVOY_HOST)
            headers = {"Authorization": "Bearer " + ENVOY_TOKEN}
            stream = session.get(url, timeout=5, verify=False, headers=headers)
            if stream.status_code == 401:
                print(dt_string,'Failed to autenticate', stream, ' generating new token')
                ENVOY_TOKEN=token_gen(None)
                headers = {"Authorization": "Bearer " + ENVOY_TOKEN}
                stream = session.get(url, timeout=5, verify=False, headers=headers)
            elif stream.status_code != 200:
                print(dt_string,'Failed connect to Envoy got ', stream)
            else:
                if is_json_valid(stream.content):
                    #print(dt_string, 'Json Response:', stream.json())
                    json_string = json.dumps(stream.json())
                    client.publish(topic= MQTT_TOPIC , payload= json_string, qos=0 )
                    if USE_FREEDS: 
                        json_string_freeds = json.dumps(round(stream.json()['consumption'][0]['wNow']))
                        client.publish(topic= MQTT_TOPIC_FREEDS , payload= json_string_freeds, qos=0 )
                    delay = poll_interval
                else:
                    print(dt_string, 'Invalid Json Response:', stream.content)
        except requests.exceptions.RequestException as e:
            print(dt_string, ' Exception fetching stream data: %s' % e)
        time.sleep(delay)

def scrape_stream_livedata():
    poll_interval = get_float_option("POLL_INTERVAL", 0.6)
    global ENVOY_TOKEN
    ENVOY_TOKEN=token_gen(ENVOY_TOKEN)
    activate_json={"enable": 1}
    while True:
        delay = max(RETRY_DELAY, 1)  # floor the error retry at 1s; poll_interval on success
        try:
            url = 'https://%s/ivp/livedata/status' % ENVOY_HOST 
            headers = {"Authorization": "Bearer " + ENVOY_TOKEN}
            stream = session.get(url, timeout=5, verify=False, headers=headers)
            if stream.status_code == 401:
                print(dt_string,'Failed to autenticate', stream, ' generating new token')
                ENVOY_TOKEN=token_gen(None)
                headers = {"Authorization": "Bearer " + ENVOY_TOKEN}
                stream = session.get(url, timeout=5, verify=False, headers=headers)
            elif stream.status_code != 200:
                print(dt_string,'Failed connect to Envoy got ', stream)
            elif is_json_valid(stream.content):
                if stream.json()['connection']['sc_stream'] == 'disabled':
                    url_activate='https://%s/ivp/livedata/stream' % ENVOY_HOST
                    print(dt_string, 'Stream is not active, trying to enable')
                    response_activate=session.post(url_activate, verify=False, headers=headers, json=activate_json)
                    if is_json_valid(response_activate.content):
                        if response_activate.json()['sc_stream']=='enabled':
                            print(dt_string, 'Success, stream is active now')
                            delay = poll_interval  # not an error, give the Envoy a moment for fresh data
                        else:
                            print(dt_string, 'Failed to activate stream ', response_activate.content)
                    else:
                        print(dt_string, 'Invalid Json Response:', response_activate.content)
                else:
                    json_string = json.dumps(stream.json())
                    #print(dt_string, 'Json Response:', json_string)
                    client.publish(topic= MQTT_TOPIC , payload= json_string, qos=0 )
                    if USE_FREEDS: 
                        json_string_freeds = json.dumps(round(stream.json()["meters"]["grid"]["agg_p_mw"]*0.001))
                        client.publish(topic= MQTT_TOPIC_FREEDS , payload= json_string_freeds, qos=0 )
                    delay = poll_interval
            elif not is_json_valid(stream.content):
                print(dt_string, 'Invalid Json Response:', stream.content)

        except requests.exceptions.RequestException as e:
            print(dt_string, ' Exception fetching stream data: %s' % e)
        time.sleep(delay)

def scrape_stream_meters():
    poll_interval = get_float_option("POLL_INTERVAL", 0.6)
    global ENVOY_TOKEN
    ENVOY_TOKEN=token_gen(ENVOY_TOKEN)
    while True:
        delay = max(RETRY_DELAY, 1)  # floor the error retry at 1s; poll_interval on success
        try:
            url = 'https://%s/ivp/meters/readings' % ENVOY_HOST
            if DEBUG: print(dt_string, 'Url:', url)
            headers = {"Authorization": "Bearer " + ENVOY_TOKEN}
            if DEBUG: print(dt_string, 'headers:', headers)
            stream = session.get(url, timeout=5, verify=False, headers=headers)
            if DEBUG: print(dt_string, 'stream:', stream.content)
            if stream.status_code == 401:
                print(dt_string,'Failed to autenticate', stream, ' generating new token')
                ENVOY_TOKEN=token_gen(None)
                headers = {"Authorization": "Bearer " + ENVOY_TOKEN}
                if DEBUG: print(dt_string, 'headers after 401:', headers)
                stream = session.get(url, timeout=5, verify=False, headers=headers)
                if DEBUG: print(dt_string, 'stream after 401:', stream.content)
            elif stream.status_code != 200:
                print(dt_string,'Failed connect to Envoy got ', stream)
                if DEBUG: print(dt_string, 'stream after != 200:', stream.content)
            else:
                if is_json_valid(stream.content):
                    if DEBUG: print(dt_string, 'Json Response:', stream.json())
                    json_string = json.dumps(stream.json())
                    client.publish(topic= MQTT_TOPIC , payload= json_string, qos=0 )
                    if USE_FREEDS: 
                        json_string_freeds = json.dumps(round(stream.json()[1]["activePower"]))
                        if DEBUG: print(dt_string, 'Json freeds:', stream.json()[1]["activePower"])
                        client.publish(topic= MQTT_TOPIC_FREEDS , payload= json_string_freeds, qos=0 )
                    delay = poll_interval
                else:
                    print(dt_string, 'Invalid Json Response:', stream.content)
        except requests.exceptions.RequestException as e:
            print(dt_string, ' Exception fetching stream data: %s' % e)
        time.sleep(delay)

def _milli(value):
    return None if value is None else round(value / 1000.0, 3)


def parse_production_inverters(payload):
    """/api/v1/production/inverters: every micro, last reported watts."""
    result = {}
    for item in payload if isinstance(payload, list) else []:
        sn = item.get('serialNumber')
        if sn:
            result[sn] = {
                'w': item.get('lastReportWatts'),
                'max_w': item.get('maxReportWatts'),
                'last_report': item.get('lastReportDate'),
            }
    return result


def parse_device_data(payload):
    """/ivp/pdm/device_data: per-micro energy counters and electrical data.

    Not every micro is listed on every call; missing ones are simply absent.
    """
    result = {}
    if not isinstance(payload, dict):
        return result
    for device in payload.values():
        if not isinstance(device, dict) or device.get('devName') != 'pcu':
            continue
        sn = device.get('sn')
        channels = device.get('channels') or []
        if not sn or not channels:
            continue
        channel = channels[0]
        reading = channel.get('lastReading') or {}
        lifetime = (channel.get('lifetime') or {}).get('joulesProduced')
        watt_hours = channel.get('wattHours') or {}
        values = {
            'wh_today': watt_hours.get('today'),
            'wh_yesterday': watt_hours.get('yesterday'),
            'wh_week': watt_hours.get('week'),
            'reading_end': reading.get('endDate'),
            'ac_v': _milli(reading.get('acVoltageINmV')),
            'ac_a': _milli(reading.get('acCurrentInmA')),
            'ac_hz': _milli(reading.get('acFrequencyINmHz')),
            'dc_v': _milli(reading.get('dcVoltageINmV')),
            'dc_a': _milli(reading.get('dcCurrentINmA')),
            'temp': reading.get('channelTemp'),
        }
        if lifetime is not None:
            values['wh_lifetime'] = round(lifetime / 3600.0, 3)
        result[sn] = {k: v for k, v in values.items() if v is not None}
    return result


def scrape_inverters():
    """Poll the per-microinverter endpoints and publish one retained document."""
    global ENVOY_TOKEN
    inverter_session = requests.Session()  # own connection, independent of the meter loop
    endpoints = (
        ('/api/v1/production/inverters', parse_production_inverters),
        ('/ivp/pdm/device_data', parse_device_data),
    )
    # Give the broker a moment to hand back our retained document, so a restart
    # does not publish a partial set of lifetime counters.
    if not inverter_cache.seeded.wait(10):
        print(dt_string, 'No retained microinverter data on', INVERTERS_TOPIC, '- starting empty')
        inverter_cache.seeded.set()  # from now on ignore our own retained echo
        client.unsubscribe(INVERTERS_TOPIC)
    print(dt_string, 'Publishing microinverter data every', INVERTERS_INTERVAL, 's to', INVERTERS_TOPIC)
    while True:
        received = 0
        for path, parse in endpoints:
            url = 'https://%s%s' % (ENVOY_HOST, path)
            try:
                response = inverter_session.get(url, timeout=30, verify=False,
                                                headers={"Authorization": "Bearer " + ENVOY_TOKEN})
                if response.status_code == 401:
                    print(dt_string, 'Failed to autenticate', path, ' generating new token')
                    ENVOY_TOKEN = token_gen(None)
                    response = inverter_session.get(url, timeout=30, verify=False,
                                                    headers={"Authorization": "Bearer " + ENVOY_TOKEN})
                if response.status_code != 200:
                    print(dt_string, 'Envoy', path, 'returned', response.status_code)
                    continue
                parsed = parse(response.json())
            except (requests.exceptions.RequestException, ValueError) as e:
                print(dt_string, 'Exception fetching', path, ': %s' % e)
                continue
            if DEBUG: print(dt_string, path, 'returned', len(parsed), 'microinverters')
            for sn, values in parsed.items():
                inverter_cache.update(sn, values)
            received += 1
        if received:
            inverters = inverter_cache.snapshot()
            document = {
                'timestamp': int(time.time()),
                'count': len(inverters),
                'inverters': inverters,
            }
            client.publish(topic=INVERTERS_TOPIC, payload=json.dumps(document), qos=0, retain=True)
        time.sleep(INVERTERS_INTERVAL)


PRODUCTION_MODE_PATH = '/ivp/mod/603980032/mode/power'
installer_tokenfile = 'data/token_installer.txt'


def token_expiry(token):
    """Expiry (unix time) from the JWT payload, or 0 if it cannot be read."""
    try:
        payload = token.split('.')[1]
        payload += '=' * (-len(payload) % 4)
        return int(json.loads(base64.urlsafe_b64decode(payload)).get('exp', 0))
    except (IndexError, ValueError, AttributeError, TypeError):
        return 0


def installer_token(force=False):
    """Installer token for the control endpoints.

    Installer tokens are only valid for 12 hours, so the cached one is renewed
    an hour before it expires (and on any 401).
    """
    token = ''
    if not force and os.path.exists(installer_tokenfile):
        with open(installer_tokenfile, 'r') as f:
            token = f.read().strip()
    if token and token_expiry(token) - time.time() > 3600:
        return token
    print(dt_string, 'Generating new installer token')
    try:
        response = requests.post('https://enlighten.enphaseenergy.com/login/login.json?',
                                 data={'user[email]': ENVOY_INSTALLER_USER,
                                       'user[password]': ENVOY_INSTALLER_PASS}, timeout=30)
        if response.status_code != 200:
            print(dt_string, 'Installer login failed with', response.status_code)
            return None
        response = requests.post('https://entrez.enphaseenergy.com/tokens', timeout=30,
                                 json={'session_id': response.json()['session_id'],
                                       'serial_num': serialNumber,
                                       'username': ENVOY_INSTALLER_USER})
        if response.status_code != 200:
            print(dt_string, 'Installer token request failed with', response.status_code)
            return None
    except (requests.exceptions.RequestException, ValueError, KeyError) as e:
        print(dt_string, 'Exception generating installer token: %s' % e)
        return None
    token = response.text.strip()
    with open(installer_tokenfile, 'w') as f:
        f.write(token)
    return token


def production_request(control_session, method, payload=None):
    """GET or PUT the production mode with the installer token (one retry on 401)."""
    url = 'https://%s%s' % (ENVOY_HOST, PRODUCTION_MODE_PATH)
    for attempt in (1, 2):
        token = installer_token(force=(attempt == 2))
        if not token:
            return None
        response = control_session.request(method, url, json=payload, timeout=30, verify=False,
                                           headers={"Authorization": "Bearer " + token})
        if response.status_code != 401:
            return response
        print(dt_string, 'Installer token rejected by the Envoy, renewing')
    return response


def scrape_production_control():
    """Publish production on/off state and apply ON/OFF commands.

    State: PRODUCTION_TOPIC (ON/OFF, retained); commands: PRODUCTION_COMMAND_TOPIC.
    ON clears powerForcedOff on the Envoy, OFF sets it (all microinverters stop).
    """
    control_session = requests.Session()
    print(dt_string, 'Production switch on', PRODUCTION_TOPIC, '(commands on', PRODUCTION_COMMAND_TOPIC + ')')
    available = None
    while True:
        command = None
        try:
            command = production_commands.get(timeout=PRODUCTION_INTERVAL)
        except queue.Empty:
            pass
        try:
            if command:
                # The Envoy expects arr [1] to force production off and [0] to release it.
                body = {'length': 1, 'arr': [1 if command == 'OFF' else 0]}
                response = production_request(control_session, 'PUT', body)
                if response is None or response.status_code not in (200, 204):
                    print(dt_string, 'Production', command, 'failed:',
                          None if response is None else response.status_code)
                else:
                    print(dt_string, 'Production switched', command)
                    time.sleep(2)  # let the Envoy apply it before reading back
            response = production_request(control_session, 'GET')
            if response is None or response.status_code != 200:
                raise ValueError('state read returned %s' % (None if response is None else response.status_code))
            forced_off = bool(response.json().get('powerForcedOff'))
            client.publish(PRODUCTION_TOPIC, 'OFF' if forced_off else 'ON', qos=1, retain=True)
            if available is not True:
                client.publish(PRODUCTION_AVAILABILITY_TOPIC, 'online', qos=1, retain=True)
                available = True
        except (requests.exceptions.RequestException, ValueError) as e:
            print(dt_string, 'Production state unavailable: %s' % e)
            if available is not False:
                client.publish(PRODUCTION_AVAILABILITY_TOPIC, 'offline', qos=1, retain=True)
                available = False


def scrape_stream():
    serial = serialNumber.encode("utf-8")
    ENVOY_PASSWORD=emupwGetMobilePasswd(serial, userName)
    print(dt_string, 'Envoy password is', ENVOY_PASSWORD)
    if DEBUG: print(dt_string, 'Username:',userName.decode())
    auth = HTTPDigestAuth(userName.decode(), ENVOY_PASSWORD)
    if DEBUG: print(dt_string, 'auth:',auth)
    marker = b'data: '
    while True:
        try:
            url = '%s://%s/stream/meter' % (ENVOY_SCHEME, ENVOY_HOST)
            if DEBUG: print(dt_string, 'Url:', url)
            # Long-lived stream, reconnects are rare, so a shared session gives almost no benefit here. It is used anyway for consistency.
            stream = session.get(url, auth=auth, stream=True, timeout=5)
#            if DEBUG: print(dt_string, 'stream:', stream.content)
            for line in stream.iter_lines():
#                if DEBUG: print(dt_string, 'Line:', line)
                if line.startswith(marker):
                    if DEBUG: print(dt_string, 'Line marker:', line)
                    data = json.loads(line.replace(marker, b''))
#                    if DEBUG: print(dt_string, 'Data:', data)
                    json_string = json.dumps(data)                                   
                    client.publish(topic= MQTT_TOPIC , payload= json_string, qos=0 )
        except requests.exceptions.RequestException as e:
            print(dt_string, ' Exception fetching stream data: %s' % e)
            time.sleep(max(RETRY_DELAY, 1))

def main():
    #Use url https://envoy.local/production.json
    #stream_thread = threading.Thread(target=scrape_stream_production)

    #Use this for batteries url https://envoy.local/ivp/livedata/status
    #stream_thread = threading.Thread(target=scrape_stream_livedata)  

    #Use url http://envoy.local/ivp/meters/reading
    #stream_thread = threading.Thread(target=scrape_stream_meters)

    if envoy_version == 5:
        stream_thread = threading.Thread(target=scrape_stream)
        stream_thread.start()
    elif BATTERY_INSTALLED:
        stream_thread = threading.Thread(target=scrape_stream_livedata)
        stream_thread.start()        
    elif envoy_version == 8:
        stream_thread = threading.Thread(target=scrape_stream_meters)
        stream_thread.start()
    elif envoy_version == 7:
        stream_thread = threading.Thread(target=scrape_stream_meters)
        stream_thread.start()
    else:
        print(dt_string,'Don''t know what version to use, will not start')

    if INVERTERS:
        if envoy_version in (7, 8):
            threading.Thread(target=scrape_inverters, daemon=True).start()
        else:
            print(dt_string, 'INVERTERS needs firmware 7 or 8, not starting the microinverter poll')

    if PRODUCTION_SWITCH:
        if envoy_version in (7, 8):
            threading.Thread(target=scrape_production_control, daemon=True).start()
        else:
            print(dt_string, 'The production switch needs firmware 7 or 8, not starting it')

if __name__ == '__main__':
    main()