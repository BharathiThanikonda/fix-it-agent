# The image cannot be pulled

Symptoms: a pod shows ImagePullBackOff or ErrImagePull and never starts. There are no
logs. If it was an update, the old pods usually keep working.

Check: read the image name and tag in the config and events. Look for a typo or a tag
that does not exist.

Fix: if an update changed the image, undo the last update. If this is the first version,
a person must correct the image name.
