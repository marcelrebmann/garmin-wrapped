source config.sh

export GARMIN_PERSONAL_API_KEY=$GARMIN_API_KEY

if [ "$1" == "--offline" ]; then
  python3 garmin_wrapped.py --year $YEAR --offline --language $LANGUAGE
else
  python3 garmin_wrapped.py --year $YEAR --language $LANGUAGE
fi
