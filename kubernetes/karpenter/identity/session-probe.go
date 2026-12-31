// Run only inside the restricted test Pod. Never log SDK or helper output.
package main

import (
	"context"
	"crypto/x509"
	"encoding/pem"
	"fmt"
	"github.com/aws/aws-sdk-go-v2/config"
	"github.com/aws/aws-sdk-go-v2/service/ec2"
	"os"
	"time"
)

func serial() string {
	b, err := os.ReadFile("/identity/tls.crt")
	if err != nil {
		panic("certificate unavailable")
	}
	block, _ := pem.Decode(b)
	if block == nil {
		panic("invalid PEM")
	}
	c, err := x509.ParseCertificate(block.Bytes)
	if err != nil {
		panic("invalid certificate")
	}
	return c.SerialNumber.Text(16)
}
func main() {
	if os.Getuid() != 65532 {
		panic("wrong uid")
	}
	ctx := context.Background()
	cfg, err := config.LoadDefaultConfig(ctx)
	if err != nil || cfg.Region != "ap-northeast-2" {
		panic("configuration")
	}
	client := ec2.NewFromConfig(cfg)
	var prevID, prevCert string
	for n := 0; n < 2; n++ {
		s := serial()
		c, err := cfg.Credentials.Retrieve(ctx)
		if err != nil || !c.CanExpire || c.AccessKeyID == prevID || serial() != s {
			panic("session retrieval")
		}
		result, err := client.DescribeAvailabilityZones(ctx, &ec2.DescribeAvailabilityZonesInput{})
		if err != nil || len(result.AvailabilityZones) == 0 {
			panic("EC2 read failed")
		}
		fmt.Println("zones", len(result.AvailabilityZones), "serial", s, "expires", c.Expires.UTC())
		if n == 1 {
			if s == prevCert {
				panic("no rotation")
			}
			fmt.Println("PASS renewed session and rotated certificate")
			return
		}
		prevID, prevCert = c.AccessKeyID, s
		time.Sleep(time.Until(c.Expires) + 3*time.Second)
	}
}
